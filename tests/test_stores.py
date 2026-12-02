"""Несколько магазинов: у каждого своя база, подключение — только с разрешения владельца бота."""
import io
import os
import sqlite3
import zipfile

import flask_app
from bot.backup import build_backup, restore_from_zip
from conftest import CHAT, USER_ID, add_product, make_init_data

SHOP2 = -1009999999999
OWNER = USER_ID          # владелец бота в тестах — тот же человек, что админ первой группы
STRANGER = 555


def photo_dir():
    return os.path.join(os.path.dirname(os.environ["DB_PATH"]), "photos")


def register(chat_id=SHOP2, name="Shop Dos"):
    flask_app.run(flask_app.notifier.db.add_store(chat_id, name, "test"))


def auth2(user_id=USER_ID):
    return {"X-Init-Data": make_init_data(user_id=user_id, start_param=str(SHOP2))}


def test_unconnected_store_sees_nothing(client, auth, tg):
    add_product(client, auth, barcode="4601234567890", name="Молоко")
    r = client.get("/api/state", headers=auth2())
    assert r.status_code == 403 and "/connect" in r.get_json()["error"]


def test_each_store_has_its_own_products(client, auth, tg):
    register()
    pid = add_product(client, auth, barcode="4601234567890", name="Молоко")["id"]
    a2 = auth2()
    s2 = client.get("/api/state", headers=a2).get_json()
    assert s2["products"] == [] and s2["store_name"] == "Shop Dos"
    assert client.get("/api/state", headers=auth).get_json()["store_name"] == "MixMarkt Base"
    assert client.get("/api/catalog", headers=a2).get_json()["items"] == []
    assert not client.get("/api/lookup/4601234567890", headers=a2).get_json().get("name")
    # чужой товар нельзя ни отметить, ни удалить, ни посмотреть фото
    for action in ("sold", "writeoff", "discount", "delete"):
        assert client.post(f"/api/products/{pid}/{action}", headers=a2).status_code == 404
    assert len(client.get("/api/state", headers=auth).get_json()["products"]) == 1
    # свой товар во втором магазине не появляется в первом
    add_product(client, a2, barcode="8410000000001", name="Jamón")
    names1 = [p["name"] for p in client.get("/api/state", headers=auth).get_json()["products"]]
    names2 = [p["name"] for p in client.get("/api/state", headers=a2).get_json()["products"]]
    assert names1 == ["Молоко"] and names2 == ["Jamón"]


def test_chat_commands_in_unconnected_group_are_ignored(chat, tg):
    chat.message("/list", chat_id=SHOP2)
    chat.message(photo="P", caption="4601234567890 25.12.2030 Сыр", chat_id=SHOP2)
    assert tg.calls == []
    chat.message("/help", chat_id=SHOP2)
    assert "/connect" in tg.texts()[-1]


def test_connect_needs_owner_approval(client, chat, tg):
    flask_app.run(flask_app.notifier.db.add_owner(OWNER))
    chat.message("/connect", chat_id=SHOP2, title="Tienda Dos", user_id=STRANGER)
    req = [m for n, m in tg.calls if n == "SendMessage" and m.chat_id == OWNER][-1]
    assert "Tienda Dos" in req.text
    assert not flask_app.run(flask_app.notifier.db.get_store(SHOP2))
    # нажать «Подключить» может только владелец
    chat.button(f"store_ok:{SHOP2}", user_id=STRANGER, private=True)
    assert not flask_app.run(flask_app.notifier.db.get_store(SHOP2))
    chat.button(f"store_ok:{SHOP2}", user_id=OWNER, private=True)
    assert flask_app.run(flask_app.notifier.db.get_store(SHOP2))
    assert any(m.chat_id == SHOP2 and "подключён" in m.text for n, m in tg.calls if n == "SendMessage")
    tg.calls.clear()
    chat.message("/list", chat_id=SHOP2)                         # теперь бот в группе работает
    assert tg.calls


def test_connect_rejected(chat, tg):
    flask_app.run(flask_app.notifier.db.add_owner(OWNER))
    chat.message("/connect", chat_id=SHOP2, user_id=STRANGER)
    chat.button(f"store_no:{SHOP2}", user_id=OWNER, private=True)
    assert not flask_app.run(flask_app.notifier.db.get_store(SHOP2))


def test_owner_bootstrap_only_once(chat, tg):
    chat.message("/owner", private=True, user_id=STRANGER)        # не админ магазина
    assert "администратор" in tg.texts()[-1]
    tg.admins.add(STRANGER)
    chat.message("/owner", private=True, user_id=USER_ID)         # админ первого магазина
    assert "владелец" in tg.texts()[-1]
    chat.message("/owner", private=True, user_id=STRANGER)        # второй владелец так не назначится
    assert "уже назначен" in tg.texts()[-1]
    chat.message("/stores", private=True, user_id=USER_ID)
    assert "MixMarkt Base" in tg.texts()[-1]


def test_store_name_by_admin_only(client, auth, chat, tg):
    tg.admins = set()
    chat.message("/store_name Тест")
    assert "администратор" in tg.texts()[-1]
    tg.admins = {USER_ID}
    chat.message("/store_name Mix Torremolinos")
    assert client.get("/api/state", headers=auth).get_json()["store_name"] == "Mix Torremolinos"


def test_backup_contains_only_own_store(client, auth, tmp_path):
    register()
    add_product(client, auth, barcode="4601234567890", name="Молоко")
    add_product(client, auth2(), barcode="8410000000001", name="Jamón")
    data, name, st = build_backup(os.environ["DB_PATH"], photo_dir(), store_chat=SHOP2, store_name="Shop Dos")
    assert st["total"] == 1 and "shop-dos" in name
    z = zipfile.ZipFile(io.BytesIO(data))
    assert "Jamón" in z.read("товары.csv").decode() and "Молоко" not in z.read("товары.csv").decode()
    assert [n for n in z.namelist() if n.startswith("фото/")] == ["фото/2_8410000000001.jpg"]
    p = tmp_path / "x.db"
    p.write_bytes(z.read("expiry.db"))
    con = sqlite3.connect(p)
    assert con.execute("SELECT DISTINCT chat_id FROM products").fetchall() == [(SHOP2,)]
    assert con.execute("SELECT chat_id FROM stores").fetchall() == [(SHOP2,)]
    con.close()


def test_daily_backups_go_to_each_store_admin(client, auth, tg):
    register()
    add_product(client, auth, name="Молоко")
    add_product(client, auth2(), barcode="8410000000001", name="Jamón")
    db = flask_app.notifier.db
    flask_app.run(db.set_setting(f"backup_chat_id:{CHAT}", "111"))
    flask_app.run(db.set_setting(f"backup_chat_id:{SHOP2}", "222"))
    tg.calls.clear()
    flask_app.run(flask_app.notifier.send_all_backups(force=True))
    docs = {m.chat_id: zipfile.ZipFile(io.BytesIO(m.document.data)) for n, m in tg.calls if n == "SendDocument"}
    assert set(docs) == {111, 222}
    assert "Молоко" in docs[111].read("товары.csv").decode() and "Jamón" not in docs[111].read("товары.csv").decode()
    assert "Jamón" in docs[222].read("товары.csv").decode() and "Молоко" not in docs[222].read("товары.csv").decode()


def test_restore_touches_only_its_store(client, auth, tmp_path):
    register()
    add_product(client, auth, barcode="4601234567890", name="Молоко")
    add_product(client, auth2(), barcode="8410000000001", name="Jamón")
    data, name, _ = build_backup(os.environ["DB_PATH"], photo_dir(), store_chat=SHOP2, store_name="Shop Dos")
    z = tmp_path / name
    z.write_bytes(data)
    # во втором магазине после копии всё удалили, в первом добавили ещё товар
    pid2 = client.get("/api/state", headers=auth2()).get_json()["products"][0]["id"]
    client.post(f"/api/products/{pid2}/delete", headers=auth2())
    add_product(client, auth, barcode="4600000000017", name="Хлеб")
    r = restore_from_zip(str(z), os.environ["DB_PATH"], photo_dir())
    assert (r["products"], r["photos"], r["stores"]) == (1, 1, 1)
    names1 = sorted(p["name"] for p in client.get("/api/state", headers=auth).get_json()["products"])
    s2 = client.get("/api/state", headers=auth2()).get_json()["products"]
    assert names1 == ["Молоко", "Хлеб"] and [p["name"] for p in s2] == ["Jamón"]
    assert client.get(s2[0]["photo"], headers=auth2()).status_code == 200


def test_old_single_store_backup_restores_into_fresh_server(client, auth, tmp_path):
    """Старая копия (до нескольких магазинов) поднимается на новом сервере и магазин подключён."""
    add_product(client, auth, barcode="4601234567890", name="Молоко")
    flask_app.run(flask_app.notifier.db.set_setting("backup_chat_id", "7"))
    data, name, _ = build_backup(os.environ["DB_PATH"], photo_dir())
    z = tmp_path / name
    z.write_bytes(data)
    con = sqlite3.connect(tmp_path / "old.db")       # имитация старой копии: без таблицы магазинов
    zz = zipfile.ZipFile(io.BytesIO(data))
    (tmp_path / "old.db").write_bytes(zz.read("expiry.db"))
    con = sqlite3.connect(tmp_path / "old.db")
    con.execute("DROP TABLE stores")
    con.commit()
    con.close()
    z2 = tmp_path / "old.zip"
    with zipfile.ZipFile(z2, "w") as out:
        out.write(tmp_path / "old.db", "expiry.db")
        for n in zz.namelist():
            if n.startswith("фото/"):
                out.writestr(n, zz.read(n))
    new_db = tmp_path / "srv" / "expiry.db"
    r = restore_from_zip(str(z2), str(new_db), str(tmp_path / "srv" / "photos"))
    assert r["products"] == 1
    con = sqlite3.connect(new_db)
    assert con.execute("SELECT chat_id FROM stores").fetchall() == [(CHAT,)]
    assert dict(con.execute("SELECT key, value FROM settings").fetchall())[f"backup_chat_id:{CHAT}"] == "7"
    con.close()


def test_morning_plan_per_store(client, auth, tg, monkeypatch):
    register()
    add_product(client, auth, name="Молоко", expiry_days=0)
    add_product(client, auth2(), barcode="8410000000001", name="Jamón", expiry_days=1)
    tg.calls.clear()
    flask_app.run(flask_app.notifier.send_morning_plan())
    plans = {m.chat_id: m.text for n, m in tg.calls if n == "SendMessage" and "План" in (m.text or "")}
    assert set(plans) == {CHAT, SHOP2}
    assert "Молоко" in plans[CHAT] and "Jamón" not in plans[CHAT]
    assert "Jamón" in plans[SHOP2] and "Молоко" not in plans[SHOP2]


def test_upgrade_keeps_existing_store(tmp_path):
    """Обновление сервера: старая база (один магазин) — магазин подключается сам, копии идут туда же,
    получатель копий становится владельцем бота."""
    from bot.db import Database
    db = Database(str(tmp_path / "old.db"))
    flask_app.run(db.init())
    flask_app.run(db.add(CHAT, "F", "4601234567890", "Молоко", flask_app.notifier.today(), "Аня"))
    flask_app.run(db.set_setting("backup_chat_id", "7"))
    flask_app.run(db.ensure_stores(frozenset({CHAT})))
    st = flask_app.run(db.get_store(CHAT))
    assert st and st["name"] == "MixMarkt Base"
    assert flask_app.run(db.get_setting(f"backup_chat_id:{CHAT}")) == "7"
    assert flask_app.run(db.owner_ids()) == {7}
    flask_app.run(db.ensure_stores(frozenset({CHAT})))      # повторный запуск ничего не ломает
    assert len(flask_app.run(db.list_stores())) == 1
