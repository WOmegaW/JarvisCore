import html
import io
import re

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from .config import Config
from .db import Database
from .notifier import Notifier
from .utils import (
    BARCODE_RE,
    decode_barcode,
    days_left_text,
    find_barcode_in_text,
    find_date,
    fmt_date,
    parse_date,
    product_card,
    status_icon,
    status_text,
)

router = Router()

HELP = (
    "🛒 <b>Бот учёта сроков годности</b>\n\n"
    "<b>Добавить товар:</b>\n"
    "• /add — бот пошагово спросит фото, штрихкод, название и срок годности\n"
    "• или быстро: отправьте <b>фото с подписью</b>\n"
    "  <code>4601234567890 25.12.2026 Молоко 3.2%</code>\n"
    "  (штрихкод, дата, название — название можно не писать)\n"
    "  Тот же товар с другим сроком — просто внесите ещё раз с новой датой.\n\n"
    "<b>Что делает бот:</b>\n"
    "🟠 за {days} дн. до окончания срока — напоминает поставить скидку {pct}%\n"
    "🔴 в день окончания срока — напоминает списать товар\n"
    "Под напоминанием есть кнопка — нажмите её, когда сделали.\n\n"
    "📱 /app — открыть удобное приложение (кнопка внутри Telegram)\n\n"
    "<b>Команды:</b>\n"
    "/list — все товары на учёте\n"
    "/soon — что нужно уценить или списать\n"
    "/show <code>N</code> — карточка товара с фото\n"
    "/find <code>штрихкод</code> — найти товар\n"
    "/writeoff <code>N</code> — списать товар №N\n"
    "/sold <code>N</code> — отметить, что товар №N продан\n"
    "/del <code>N</code> — удалить ошибочную запись\n"
    "/check — проверить сроки прямо сейчас\n"
    "/backup — резервная копия товаров магазина (администратору в личку, настройка — /backup_here)\n"
    "/store_name <code>Название</code> — название магазина в приложении\n"
    "/cancel — отменить добавление\n"
    "/id — ID этого чата"
)


class AddProduct(StatesGroup):
    photo = State()
    barcode = State()
    name = State()
    expiry = State()


def who(message_or_cb) -> str:
    u = message_or_cb.from_user
    return u.full_name if u else "кто-то"


async def download_photo(bot: Bot, file_id: str) -> bytes | None:
    try:
        buf = io.BytesIO()
        await bot.download(file_id, destination=buf)
        return buf.getvalue()
    except Exception:
        return None


# ---------- общие команды ----------

@router.message(Command("start", "help"))
async def cmd_help(message: Message, cfg: Config, db: Database):
    if message.chat.type != "private" and not await db.get_store(message.chat.id):
        await message.answer("🏪 Этот магазин ещё не подключён к боту.\n"
                             "Напишите /connect — владелец бота получит запрос и подключит магазин "
                             "с его собственной, отдельной базой товаров.")
        return
    await message.answer(HELP.format(days=cfg.discount_days_before, pct=cfg.discount_percent))


@router.message(Command("app"))
async def cmd_app(message: Message, notifier: Notifier):
    if message.chat.type == "private":
        await message.answer("Приложение открывается из рабочей группы: напишите /app там.")
        return
    link = await notifier.app_link(message.chat.id)
    if not link:
        await message.answer("Приложение выключено в настройках (WEBAPP=0).")
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📦 Открыть учёт", url=link)]])
    await message.answer(
        "📱 <b>Учёт сроков годности</b>\n\n"
        "Нажмите кнопку, чтобы открыть приложение: список товаров, добавление с фото "
        "и сканером штрихкода, отметки о скидке и списании.\n\n"
        "Совет: закрепите это сообщение 📌",
        reply_markup=kb,
    )


# ---------- магазины: подключение, владелец, название ----------

ADMIN_STATUSES = ("creator", "administrator")


async def is_owner(db: Database, cfg: Config, user_id: int) -> bool:
    return user_id in cfg.owner_ids or user_id in await db.owner_ids()


async def admin_stores(bot: Bot, db: Database, user_id: int) -> list[dict]:
    """Магазины, в группах которых человек — администратор (им приходят резервные копии)."""
    out = []
    for st in await db.list_stores():
        try:
            m = await bot.get_chat_member(st["chat_id"], user_id)
            if m.status in ADMIN_STATUSES:
                out.append(st)
        except Exception:
            continue
    return out


def store_title(st: dict | None, fallback: str = "магазин") -> str:
    return (st or {}).get("name") or fallback


@router.message(Command("connect"))
async def cmd_connect(message: Message, bot: Bot, cfg: Config, db: Database):
    if message.chat.type == "private":
        await message.answer("Команду /connect нужно написать в <b>группе магазина</b>, куда добавлен бот.")
        return
    if await db.get_store(message.chat.id):
        await message.reply("✅ Этот магазин уже подключён. Приложение: /app")
        return
    owners = set(cfg.owner_ids) | await db.owner_ids()
    if not owners:
        await message.reply("Владелец бота ещё не назначен — подключить магазин пока некому.")
        return
    title = html.escape(message.chat.title or "Без названия")
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Подключить", callback_data=f"store_ok:{message.chat.id}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data=f"store_no:{message.chat.id}"),
    ]])
    sent = 0
    for owner in owners:
        try:
            await bot.send_message(owner, f"🏪 <b>Запрос на подключение магазина</b>\n\nГруппа: <b>{title}</b>\n"
                                          f"Просит: {html.escape(who(message))}\n\nУ магазина будет своя отдельная база "
                                          f"товаров — другие магазины её не увидят.", reply_markup=kb)
            sent += 1
        except Exception:
            continue
    await message.reply("📨 Запрос отправлен владельцу бота. Как только он подтвердит, магазин заработает."
                        if sent else "Не получилось связаться с владельцем бота — пусть он напишет боту в личку /start.")


@router.callback_query(F.data.startswith("store_ok:") | F.data.startswith("store_no:"))
async def on_store_request(cb: CallbackQuery, bot: Bot, cfg: Config, db: Database):
    if not await is_owner(db, cfg, cb.from_user.id):
        await cb.answer("Подключать магазины может только владелец бота", show_alert=True)
        return
    action, raw = cb.data.split(":", 1)
    chat_id = int(raw)
    msg = cb.message if isinstance(cb.message, Message) else None
    if action == "store_no":
        await cb.answer("Отклонено")
        if msg:
            await msg.edit_text((msg.html_text or "") + "\n\n<b>❌ Отклонено</b>")
        try:
            await bot.send_message(chat_id, "❌ Владелец бота отклонил подключение этого магазина.")
        except Exception:
            pass
        return
    try:
        chat = await bot.get_chat(chat_id)
        title = chat.title
    except Exception:
        title = None
    await db.add_store(chat_id, title, who(cb))
    await cb.answer("Магазин подключён ✅")
    if msg:
        await msg.edit_text((msg.html_text or "") + "\n\n<b>✅ Подключён</b>")
    try:
        await bot.send_message(chat_id, "✅ <b>Магазин подключён!</b> У вас своя отдельная база товаров.\n\n"
                                        "📱 Приложение — /app (закрепите сообщение с кнопкой)\n"
                                        "🏷 Название в приложении — /store_name Название\n"
                                        "💾 Резервные копии — администратор группы пишет мне в личку /backup_here\n"
                                        "❓ Все команды — /help")
    except Exception:
        pass


@router.message(Command("owner"))
async def cmd_owner(message: Message, bot: Bot, cfg: Config, db: Database):
    """Назначить владельца бота (тот, кто подтверждает подключение новых магазинов). Только если
    владельца ещё нет и человек — администратор уже подключённого магазина."""
    uid = message.from_user.id
    if await is_owner(db, cfg, uid):
        await message.answer("👑 Вы — владелец бота: вам приходят запросы на подключение магазинов. Список: /stores")
        return
    if set(cfg.owner_ids) | await db.owner_ids():
        await message.answer("Владелец бота уже назначен.")
        return
    if not await admin_stores(bot, db, uid):
        await message.answer("Стать владельцем может только администратор группы уже подключённого магазина.")
        return
    await db.add_owner(uid)
    await message.answer("👑 Готово! Теперь вы — владелец бота: запросы на подключение новых магазинов будут приходить сюда.")


@router.message(Command("stores"))
async def cmd_stores(message: Message, cfg: Config, db: Database):
    if not await is_owner(db, cfg, message.from_user.id):
        await message.answer("Список магазинов видит только владелец бота.")
        return
    stores = await db.list_stores()
    lines = [f"🏪 <b>Подключённые магазины ({len(stores)})</b>\n"]
    for st in stores:
        n = len(await db.list_open(st["chat_id"]))
        lines.append(f"• {html.escape(store_title(st, 'без названия'))} — товаров на полке: {n}")
    lines.append("\nНовый магазин: добавьте бота в его группу и напишите там /connect.")
    await message.answer("\n".join(lines))


@router.message(Command("store_name"))
async def cmd_store_name(message: Message, command: CommandObject, bot: Bot, db: Database):
    if message.chat.type == "private":
        await message.answer("Название меняют в группе магазина: /store_name Название")
        return
    name = (command.args or "").strip()[:40]
    if not name:
        st = await db.get_store(message.chat.id)
        await message.reply(f"Сейчас: <b>{html.escape(store_title(st, 'без названия'))}</b>\n"
                            "Поменять: /store_name Новое название")
        return
    try:
        m = await bot.get_chat_member(message.chat.id, message.from_user.id)
        if m.status not in ADMIN_STATUSES:
            await message.reply("Название может поменять только администратор группы.")
            return
    except Exception:
        pass
    await db.set_store_name(message.chat.id, name)
    await message.reply(f"🏷 Название магазина: <b>{html.escape(name)}</b> — оно будет в шапке приложения.")


# ---------- резервные копии (у каждого магазина — своя) ----------

@router.message(Command("backup_here"))
async def cmd_backup_here(message: Message, bot: Bot, db: Database, notifier: Notifier):
    if message.chat.type != "private":
        await message.reply("Напишите /backup_here мне в <b>личный чат</b> — туда я буду присылать копии.")
        return
    stores = await admin_stores(bot, db, message.from_user.id)
    if not stores:
        await message.answer("Резервные копии получает администратор группы магазина. "
                             "Попросите владельца группы сделать вас администратором.")
        return
    for st in stores:
        await db.set_setting(f"backup_chat_id:{st['chat_id']}", str(message.chat.id))
    names = ", ".join(html.escape(store_title(st)) for st in stores)
    await message.answer(
        f"💾 Готово! Каждое утро буду присылать сюда резервную копию магазина: <b>{names}</b> — "
        "база, таблица для Excel и фото товаров. Telegram хранит эти файлы бессрочно.\n\nСейчас пришлю…"
    )
    for st in stores:
        try:
            await notifier.send_backup(st["chat_id"], force=True, max_fetch=40)
        except Exception as e:
            await message.answer(f"Не получилось собрать копию: {html.escape(str(e))}. Попробуйте /backup позже.")


@router.message(Command("backup"))
async def cmd_backup(message: Message, bot: Bot, db: Database, notifier: Notifier):
    if message.chat.type == "private":
        chats = [st["chat_id"] for st in await admin_stores(bot, db, message.from_user.id)]
        if not chats:
            await message.answer("Резервные копии доступны только администраторам групп магазинов.")
            return
    else:
        chats = [message.chat.id]
    if not [c for c in chats if await db.get_setting(f"backup_chat_id:{c}")]:
        await message.reply("Сначала администратор группы пишет мне /backup_here в <b>личный чат</b> — туда придёт копия.")
        return
    for c in chats:
        try:
            await notifier.send_backup(c, force=True, max_fetch=40)
        except Exception as e:
            await message.reply(f"Не получилось собрать копию: {html.escape(str(e))}")
            return
    if message.chat.type != "private":
        await message.reply("💾 Резервная копия отправлена администратору магазина в личный чат.")


@router.message(Command("id"))
async def cmd_id(message: Message):
    await message.answer(f"ID этого чата: <code>{message.chat.id}</code>")


@router.message(Command("cancel"), StateFilter("*"))
async def cmd_cancel(message: Message, state: FSMContext):
    if await state.get_state() is None:
        await message.answer("Нечего отменять.")
        return
    await state.clear()
    await message.answer("❌ Добавление отменено.")


# ---------- пошаговое добавление ----------

@router.message(Command("add"))
async def cmd_add(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(AddProduct.photo)
    await message.reply("📸 Шаг 1/4. Пришлите <b>фото товара</b>.\n(/cancel — отменить)")


async def after_barcode(message: Message, state: FSMContext, db: Database, barcode: str, prefix: str = "") -> None:
    """Штрихкод известен: если такой товар уже вносили — подставляем название и сразу спрашиваем срок."""
    await state.update_data(barcode=barcode)
    known = await db.last_by_barcode(message.chat.id, barcode)
    if known and known.name:
        await state.update_data(name=known.name)
        await state.set_state(AddProduct.expiry)
        await message.reply(
            f"{prefix}🔁 Этот товар уже вносили: <b>{html.escape(known.name)}</b>\n\n"
            "📅 Введите <b>срок годности</b>, например <code>25.12.2026</code>\n"
            "(другое название можно поправить потом в /app)"
        )
        return
    await state.set_state(AddProduct.name)
    await message.reply(f"{prefix}✏️ Шаг 3/4. Напишите <b>название товара</b> (или «-», чтобы пропустить).")


@router.message(AddProduct.photo, F.photo)
async def add_photo(message: Message, state: FSMContext, bot: Bot, db: Database):
    file_id = message.photo[-1].file_id
    await state.update_data(photo=file_id)

    barcode = find_barcode_in_text(message.caption or "")
    if not barcode:
        data = await download_photo(bot, file_id)
        barcode = decode_barcode(data) if data else None
    if barcode:
        await after_barcode(message, state, db, barcode, f"🔢 Штрихкод распознан: <code>{barcode}</code>\n\n")
        return
    await state.set_state(AddProduct.barcode)
    await message.reply(
        "🔢 Шаг 2/4. Введите <b>штрихкод</b> цифрами (под полосками на упаковке)\n"
        "или пришлите чёткое фото штрихкода."
    )


@router.message(AddProduct.photo)
async def add_photo_wrong(message: Message):
    await message.reply("Нужно именно фото товара 📸 (или /cancel).")


@router.message(AddProduct.barcode, F.photo)
async def add_barcode_photo(message: Message, state: FSMContext, bot: Bot, db: Database):
    data = await download_photo(bot, message.photo[-1].file_id)
    barcode = decode_barcode(data) if data else None
    if not barcode:
        await message.reply("Не получилось прочитать штрихкод с фото 😔 Введите цифры вручную.")
        return
    await after_barcode(message, state, db, barcode, f"🔢 Штрихкод: <code>{barcode}</code>\n\n")


@router.message(AddProduct.barcode, F.text)
async def add_barcode_text(message: Message, state: FSMContext, db: Database):
    barcode = message.text.replace(" ", "").strip()
    if not BARCODE_RE.match(barcode):
        await message.reply("Штрихкод — это только цифры, например <code>4601234567890</code>. Попробуйте ещё раз.")
        return
    await after_barcode(message, state, db, barcode)


@router.message(AddProduct.name, F.text)
async def add_name(message: Message, state: FSMContext):
    name = message.text.strip()
    await state.update_data(name=None if name in {"-", "—", ""} else name[:100])
    await state.set_state(AddProduct.expiry)
    await message.reply(
        "📅 Шаг 4/4. Введите <b>срок годности</b> (до какого числа годен).\n"
        "Например: <code>25.12.2026</code> или <code>25.12</code>"
    )


@router.message(AddProduct.expiry, F.text)
async def add_expiry(message: Message, state: FSMContext, db: Database, notifier: Notifier):
    today = notifier.today()
    expiry = parse_date(message.text, today)
    if expiry is None:
        await message.reply("Не понял дату 🤔 Напишите так: <code>25.12.2026</code>")
        return
    if expiry < today:
        await message.reply(
            f"Эта дата уже прошла ({fmt_date(expiry)}). Такой товар нужно сразу списать.\n"
            "Если ошиблись — введите дату ещё раз."
        )
        return
    data = await state.get_data()
    await state.clear()
    await save_product(message, db, notifier, data["photo"], data["barcode"], data.get("name"), expiry)


@router.message(StateFilter(AddProduct.barcode, AddProduct.name, AddProduct.expiry))
async def add_wrong_input(message: Message):
    await message.reply("Ожидаю текст. Или /cancel, чтобы отменить.")


# ---------- быстрое добавление: фото с подписью ----------

@router.message(StateFilter(None), F.photo, F.caption)
async def quick_add(message: Message, db: Database, notifier: Notifier):
    caption = message.caption
    barcode = find_barcode_in_text(caption)
    today = notifier.today()
    # убираем штрихкод из подписи, чтобы его цифры не мешали распознать дату
    rest = caption.replace(barcode, " ", 1) if barcode else caption
    found = find_date(rest, today)
    if not barcode or not found:
        # не похоже на товар — молча игнорируем обычные фото в группе
        return
    expiry, (a, b) = found
    if expiry < today:
        await message.reply(f"Дата {fmt_date(expiry)} уже прошла — такой товар нужно списать, а не добавлять.")
        return
    # название — всё, что осталось после штрихкода и даты
    rest = rest[:a] + " " + rest[b:]
    m = QTY_RE.search(rest)          # «6шт» / «x6» по привычке — просто убираем из названия
    if m:
        rest = rest[:m.start()] + " " + rest[m.end():]
    name = " ".join(rest.split())[:100] or None
    if not name:
        known = await db.last_by_barcode(message.chat.id, barcode)
        name = known.name if known else None
    await save_product(message, db, notifier, message.photo[-1].file_id, barcode, name, expiry)


QTY_RE = re.compile(r"(?:^|\s)(\d{1,4})\s*шт\.?(?=\s|$)|(?:^|\s)[xх×*](\d{1,4})(?=\s|$)", re.IGNORECASE)


async def save_product(message: Message, db: Database, notifier: Notifier,
                       photo: str, barcode: str, name: str | None, expiry, qty: int = 1) -> None:
    pid = await db.add(message.chat.id, photo, barcode, name, expiry, who(message), qty)
    product = await db.get(pid)
    today = notifier.today()
    await message.reply("✅ <b>Товар добавлен на учёт</b>\n\n" + product_card(product, today))
    # если срок уже близко — оповещение сразу, не дожидаясь утра
    await notifier.notify_product(product)


# ---------- просмотр ----------

@router.message(Command("list"))
async def cmd_list(message: Message, db: Database, notifier: Notifier, cfg: Config):
    items = await db.list_open(message.chat.id)
    if not items:
        await message.answer("Список пуст. Добавьте товар: /add")
        return
    today = notifier.today()
    lines = [f"📋 <b>Товары на учёте ({len(items)})</b>\n"]
    for p in items:
        icon = status_icon(p, today, cfg.discount_days_before)
        lines.append(
            f"{icon} <code>#{p.id}</code> {html.escape(p.title)} — {fmt_date(p.expiry_date)} "
            f"({days_left_text(p.expiry_date, today)})"
        )
    lines.append("\n🟢 в порядке  🟠 пора уценить  🏷 уценён  🔴 списать")
    await send_long(message, "\n".join(lines))


@router.message(Command("soon"))
async def cmd_soon(message: Message, db: Database, notifier: Notifier, cfg: Config):
    today = notifier.today()
    items = [p for p in await db.list_open(message.chat.id)
             if (p.expiry_date - today).days <= cfg.discount_days_before]
    if not items:
        await message.answer("👍 Ничего уценять или списывать не нужно.")
        return
    lines = ["⏰ <b>Требуют внимания</b>\n"]
    for p in items:
        left = (p.expiry_date - today).days
        if left <= 0:
            action = "СПИСАТЬ"
        elif p.status == "discounted":
            action = "уценён"
        else:
            action = f"поставить скидку {cfg.discount_percent}%"
        icon = status_icon(p, today, cfg.discount_days_before)
        lines.append(f"{icon} <code>#{p.id}</code> {html.escape(p.title)} — {fmt_date(p.expiry_date)} → {action}")
    lines.append("\nФото товара: /show <code>номер</code>")
    await send_long(message, "\n".join(lines))


async def send_long(message: Message, text: str) -> None:
    while text:
        if len(text) <= 4000:
            await message.answer(text)
            return
        cut = text.rfind("\n", 0, 4000)
        await message.answer(text[:cut])
        text = text[cut + 1:]


def parse_id(command: CommandObject) -> int | None:
    arg = (command.args or "").strip().lstrip("#")
    return int(arg) if arg.isdigit() else None


@router.message(Command("show"))
async def cmd_show(message: Message, command: CommandObject, db: Database, notifier: Notifier):
    pid = parse_id(command)
    p = await db.get(pid) if pid else None
    if not p or p.chat_id != message.chat.id:
        await message.reply("Укажите номер товара, например: /show 12")
        return
    await message.answer_photo(p.photo_file_id, caption=product_card(p, notifier.today()))


@router.message(Command("find"))
async def cmd_find(message: Message, command: CommandObject, db: Database, notifier: Notifier):
    code = (command.args or "").replace(" ", "")
    if not code.isdigit():
        await message.reply("Укажите штрихкод: /find 4601234567890")
        return
    items = await db.find_by_barcode(message.chat.id, code)
    if not items:
        await message.reply("Такой штрихкод не найден.")
        return
    today = notifier.today()
    lines = [f"🔎 Найдено: {len(items)}\n"]
    for p in items:
        lines.append(f"<code>#{p.id}</code> {html.escape(p.title)} — {fmt_date(p.expiry_date)}, "
                     f"{status_text(p) if p.is_closed else days_left_text(p.expiry_date, today)}")
    await message.answer("\n".join(lines))


@router.message(Command("check"))
async def cmd_check(message: Message, notifier: Notifier):
    await message.answer("🔄 Проверяю сроки...")
    await notifier.run_checks(chat_id=message.chat.id)
    await message.answer("Готово. Список того, что требует внимания: /soon")


# ---------- изменение статуса ----------

def parse_id_qty(command: CommandObject) -> tuple[int | None, int | None]:
    parts = (command.args or "").replace("#", " ").split()
    pid = int(parts[0]) if parts and parts[0].isdigit() else None
    qty = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() and int(parts[1]) > 0 else None
    return pid, qty


async def take_command(message: Message, command: CommandObject, db: Database, kind: str) -> None:
    pid, _ = parse_id_qty(command)
    p = await db.get(pid) if pid else None
    if not p or p.chat_id != message.chat.id:
        cmd = "writeoff" if kind == "writeoff" else "sold"
        await message.reply(f"Укажите номер товара: /{cmd} 12")
        return
    if p.is_closed:
        await message.reply(f"Этот товар уже {status_text(p)}.")
        return
    name = who(message)
    ok = await (db.set_written_off(p.id, name) if kind == "writeoff" else db.set_sold(p.id, name))
    if not ok:
        await message.reply("Не получилось — попробуйте ещё раз.")
        return
    verb = "🗑 Списано" if kind == "writeoff" else "💰 Продано"
    await message.reply(f"{verb}: <code>#{p.id}</code> {html.escape(p.title)} "
                        f"(до {fmt_date(p.expiry_date)}, {html.escape(name)})")


@router.message(Command("writeoff"))
async def cmd_writeoff(message: Message, command: CommandObject, db: Database):
    await take_command(message, command, db, "writeoff")


@router.message(Command("sold"))
async def cmd_sold(message: Message, command: CommandObject, db: Database):
    await take_command(message, command, db, "sold")


@router.message(Command("del"))
async def cmd_del(message: Message, command: CommandObject, db: Database):
    pid = parse_id(command)
    if not pid or not await db.delete(pid, message.chat.id):
        await message.reply("Укажите номер товара, например: /del 12")
        return
    await message.reply(f"Запись <code>#{pid}</code> удалена.")


@router.callback_query(F.data.startswith("disc:") | F.data.startswith("off:") | F.data.startswith("sold:"))
async def on_button(cb: CallbackQuery, db: Database):
    action, raw_id = cb.data.split(":", 1)
    pid = int(raw_id)
    p = await db.get(pid)
    if not p or p.chat_id != cb.message.chat.id:
        await cb.answer("Товар не найден", show_alert=True)
        return
    name = who(cb)
    if action == "disc":
        ok = await db.set_discounted(pid, name)
        note = f"✅ Скидку поставил(а): {html.escape(name)}"
        fail = "Уже отмечено ранее"
    elif action == "sold":
        ok = await db.set_sold(pid, name)
        note = f"💰 Всё продано — отметил(а): {html.escape(name)}"
        fail = f"Товар уже {status_text(p)}"
    else:
        ok = await db.set_written_off(pid, name)
        note = f"🗑 Списал(а): {html.escape(name)}"
        fail = f"Товар уже {status_text(p)}"
    msg = cb.message if isinstance(cb.message, Message) else None  # старые сообщения бывают недоступны
    if not ok:
        await cb.answer(fail)
        if msg:
            await msg.edit_reply_markup(reply_markup=None)
        return
    await cb.answer("Спасибо! Отмечено 👍")
    if msg:
        caption = (msg.html_text or "") + f"\n\n<b>{note}</b>"
        await msg.edit_caption(caption=caption[:1024], reply_markup=None)
