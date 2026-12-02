"""Резервная копия: всё, чтобы не сканировать товары заново, если сервер или бот «лягут».

Архив `mixalmacen-backup-ГГГГ-ММ-ДД.zip`:
- `expiry.db`        — полная копия базы (из неё бот восстанавливается одной командой);
- `товары.csv`       — все товары таблицей (открывается в Excel / Google Таблицах / Numbers);
- `фото/`            — фото каждого товара (уменьшенные, чтобы архив был небольшим);
- `ПРОЧТИ.txt`       — что это и как восстановить.

Архив бот присылает в личный чат владельцу (команда /backup_here) — Telegram хранит его
бессрочно, независимо от PythonAnywhere. Восстановление: `python -m bot.restore <архив.zip>`.
"""
import csv
import io
import os
import sqlite3
import tempfile
import zipfile
from datetime import date

MAX_ZIP_BYTES = 45 * 1024 * 1024   # Telegram принимает от бота файлы до 50 МБ
PHOTO_SIZE = 480

README = """{store} — резервная копия учёта сроков ({day})

Что внутри:
  expiry.db     — база товаров магазина (сроки, кто что отметил).
  товары.csv    — те же товары таблицей. Открывается в Excel, Google Таблицах, Numbers.
  фото/         — фото товаров: «номер_штрихкод.jpg».

Товаров в копии: {total} (на полке: {open}). Фото: {photos}.

Восстановление трогает только магазин(ы) из этой копии — товары других
магазинов остаются как были.

Как восстановить из этой копии (PythonAnywhere → Bash):
  1. Загрузите этот zip в папку ~/JarvisCore (вкладка Files → Upload a file).
  2. Выполните:
       cd ~/JarvisCore && ~/venv/bin/python -m bot.restore {name}
  3. Web → Reload.
Текущая база перед восстановлением сохраняется рядом (expiry.db.before-restore-...).
"""


def _consistent_copy(db_path: str, dst: str) -> None:
    """Копия базы «на ходу» без риска поймать её на середине записи."""
    src = sqlite3.connect(db_path)
    out = sqlite3.connect(dst)
    with out:
        src.backup(out)
    src.close()
    out.close()


def _thumb(path: str) -> bytes | None:
    try:
        from PIL import Image, ImageOps
    except ImportError:
        with open(path, "rb") as f:
            return f.read()
    try:
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((PHOTO_SIZE, PHOTO_SIZE))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=78)
            return buf.getvalue()
    except Exception:
        return None


STATUS_RU = {"active": "на полке", "discounted": "уценён", "written_off": "списан", "sold": "продан"}


def _slug(text: str | None) -> str:
    import re
    s = re.sub(r"[^0-9A-Za-zА-Яа-яЁё]+", "-", text or "").strip("-").lower()
    return s[:30] or "magazin"


def build_backup(db_path: str, photo_dir: str, today: date | None = None,
                 fetch_photo=None, max_fetch: int | None = None,
                 store_chat: int | None = None, store_name: str | None = None) -> tuple[bytes, str, dict]:
    """Собирает архив. store_chat — только товары ЭТОГО магазина (у каждого магазина своя копия,
    чужих товаров в ней нет). fetch_photo(file_id) -> bytes | None — докачать фото, которого нет
    на диске. Возвращает (zip, имя, статистика)."""
    today = today or date.today()
    name = (f"backup-{_slug(store_name)}-{today.isoformat()}.zip" if store_chat is not None
            else f"mixalmacen-backup-{today.isoformat()}.zip")
    with tempfile.TemporaryDirectory() as tmp:
        db_copy = os.path.join(tmp, "expiry.db")
        _consistent_copy(db_path, db_copy)
        con = sqlite3.connect(db_copy)
        con.row_factory = sqlite3.Row
        if store_chat is not None:
            # из копии убираем всё чужое: другие магазины, их настройки, черновики, владельцев
            con.execute("DELETE FROM products WHERE chat_id != ?", (store_chat,))
            con.execute("DELETE FROM events WHERE chat_id != ?", (store_chat,))
            con.execute("DELETE FROM fsm")
            con.execute("DELETE FROM stores WHERE chat_id != ?", (store_chat,))
            con.execute("DELETE FROM settings WHERE key NOT LIKE ?", (f"%:{store_chat}",))
            con.commit()
            con.execute("VACUUM")
        rows = con.execute("SELECT * FROM products ORDER BY id").fetchall()
        con.close()

        buf = io.BytesIO()
        stats = {"total": len(rows), "open": 0, "photos": 0, "photos_skipped": 0, "fetched": 0}
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(db_copy, "expiry.db")

            table = io.StringIO()
            w = csv.writer(table, delimiter=";")
            w.writerow(["Номер", "Штрихкод", "Название", "Годен до", "На полке, шт", "Внесено, шт",
                        "Продано, шт", "Списано, шт", "Статус", "Добавил(а)", "Добавлено",
                        "Скидку поставил(а)", "Продажу отметил(а)", "Списал(а)", "Фото"])
            for r in rows:
                if r["status"] not in ("written_off", "sold"):
                    stats["open"] += 1
                photo_name = f"фото/{r['id']}_{r['barcode']}.jpg"
                w.writerow([r["id"], r["barcode"], r["name"] or "", _ru_date(r["expiry_date"]), r["quantity"],
                            r["initial_qty"], r["sold_qty"], r["written_off_qty"],
                            STATUS_RU.get(r["status"], r["status"]), r["added_by"] or "", r["added_at"] or "",
                            r["discount_by"] or "", r["sold_by"] or "", r["writeoff_by"] or "", photo_name])
            # «﻿» — чтобы Excel сразу понял кириллицу
            z.writestr("товары.csv", "﻿" + table.getvalue())

            for r in rows:
                data = None
                local = os.path.join(photo_dir, f"{r['id']}.jpg")
                if os.path.exists(local):
                    data = _thumb(local)
                elif fetch_photo and r["photo_file_id"] and (max_fetch is None or stats["fetched"] < max_fetch):
                    stats["fetched"] += 1
                    raw = fetch_photo(r["photo_file_id"])
                    if raw:
                        os.makedirs(photo_dir, exist_ok=True)
                        with open(local, "wb") as f:   # заодно кэшируем на диске
                            f.write(raw)
                        data = _thumb(local)
                if not data:
                    continue
                if buf.tell() + len(data) > MAX_ZIP_BYTES - 200_000:
                    stats["photos_skipped"] += 1
                    continue
                z.writestr(f"фото/{r['id']}_{r['barcode']}.jpg", data)
                stats["photos"] += 1

            z.writestr("ПРОЧТИ.txt", README.format(day=today.strftime("%d.%m.%Y"), name=name,
                                                    store=store_name or "MixAlmacén", **stats))
        return buf.getvalue(), name, stats


def _ru_date(iso: str) -> str:
    try:
        return date.fromisoformat(iso).strftime("%d.%m.%Y")
    except (TypeError, ValueError):
        return iso or ""


def _cols(con: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in con.execute(f"PRAGMA table_info({table})")]


def restore_from_zip(zip_path: str, db_path: str, photo_dir: str) -> dict:
    """Возвращает товары (и фото) из архива. Трогает ТОЛЬКО магазины, которые есть в архиве:
    их товары заменяются товарами из копии, остальные магазины остаются как были.
    Подходит и для старых копий (один магазин, до подключения нескольких магазинов).
    Текущая база перед восстановлением сохраняется рядом."""
    from datetime import datetime
    from .db import SCHEMA
    with zipfile.ZipFile(zip_path) as z:
        names = set(z.namelist())
        if "expiry.db" not in names:
            raise ValueError("В архиве нет expiry.db — это не резервная копия бота")
        os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        os.makedirs(photo_dir, exist_ok=True)
        saved = None
        if os.path.exists(db_path):
            saved = f"{db_path}.before-restore-{datetime.now():%Y%m%d-%H%M%S}"
            _consistent_copy(db_path, saved)
        photos_by_old = {}
        for item in names:
            if item.startswith("фото/") and item.endswith(".jpg"):
                pid = os.path.basename(item).split("_", 1)[0]
                if pid.isdigit():
                    photos_by_old[int(pid)] = item

        with tempfile.TemporaryDirectory() as tmp:
            z.extract("expiry.db", tmp)
            src = sqlite3.connect(os.path.join(tmp, "expiry.db"))
            src.row_factory = sqlite3.Row
            dst = sqlite3.connect(db_path)
            dst.executescript(SCHEMA)
            from .db import MIGRATIONS
            have = set(_cols(dst, "products"))
            for col, ddl in MIGRATIONS.items():
                if col not in have:
                    dst.execute(f"ALTER TABLE products ADD COLUMN {col} {ddl}")
            src_tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}

            p_cols = [c for c in _cols(src, "products") if c != "id" and c in set(_cols(dst, "products"))]
            e_cols = ([c for c in _cols(src, "events") if c not in ("id", "product_id")
                       and c in set(_cols(dst, "events"))] if "events" in src_tables else [])
            chats = [r[0] for r in src.execute("SELECT DISTINCT chat_id FROM products")]
            if "stores" in src_tables:
                chats += [r[0] for r in src.execute("SELECT chat_id FROM stores") if r[0] not in chats]

            n = photos = 0
            with dst:
                for chat in chats:
                    # прежние товары этого магазина (и их фото) заменяются копией
                    for (old_id,) in dst.execute("SELECT id FROM products WHERE chat_id = ?", (chat,)).fetchall():
                        try:
                            os.remove(os.path.join(photo_dir, f"{old_id}.jpg"))
                        except OSError:
                            pass
                    dst.execute("DELETE FROM events WHERE chat_id = ?", (chat,))
                    dst.execute("DELETE FROM products WHERE chat_id = ?", (chat,))

                    store = None
                    if "stores" in src_tables:
                        store = src.execute("SELECT * FROM stores WHERE chat_id = ?", (chat,)).fetchone()
                    dst.execute("INSERT INTO stores (chat_id, name, added_by, active) VALUES (?, ?, ?, 1) "
                                "ON CONFLICT(chat_id) DO UPDATE SET active = 1, "
                                "name = COALESCE(stores.name, excluded.name)",
                                (chat, store["name"] if store else None, store["added_by"] if store else None))
                    if "settings" in src_tables:
                        for k, v in src.execute("SELECT key, value FROM settings WHERE key LIKE ?", (f"%:{chat}",)):
                            dst.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))

                    id_map = {}
                    for r in src.execute("SELECT * FROM products WHERE chat_id = ? ORDER BY id", (chat,)):
                        cur = dst.execute(f"INSERT INTO products ({', '.join(p_cols)}) "
                                          f"VALUES ({', '.join('?' * len(p_cols))})", [r[c] for c in p_cols])
                        id_map[r["id"]] = cur.lastrowid
                        n += 1
                    if e_cols:
                        for r in src.execute("SELECT * FROM events WHERE chat_id = ? ORDER BY id", (chat,)):
                            if r["product_id"] in id_map:
                                dst.execute(f"INSERT INTO events (product_id, {', '.join(e_cols)}) "
                                            f"VALUES (?, {', '.join('?' * len(e_cols))})",
                                            [id_map[r["product_id"]], *[r[c] for c in e_cols]])
                    for old, new in id_map.items():
                        if old in photos_by_old:
                            with open(os.path.join(photo_dir, f"{new}.jpg"), "wb") as f:
                                f.write(z.read(photos_by_old[old]))
                            photos += 1
            if "settings" in src_tables:
                # старая копия (один магазин): получатель копий = владелец и получатель копий магазина
                old = src.execute("SELECT value FROM settings WHERE key = 'backup_chat_id'").fetchone()
                if old and old[0]:
                    for chat in chats:
                        dst.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                                    (f"backup_chat_id:{chat}", old[0]))
                    dst.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('owner_ids', ?)", (old[0],))
            dst.commit()
            src.close()
            dst.close()
    return {"products": n, "photos": photos, "previous": saved, "stores": len(chats)}
