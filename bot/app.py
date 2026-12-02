"""Сборка бота — общая для обоих режимов запуска:
- polling (bot/main.py): бот работает постоянно на своём сервере/VPS;
- webhook (flask_app.py + bot/daily.py): для бесплатного PythonAnywhere."""
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, CallbackQuery, Message, TelegramObject

from .config import Config
from .db import Database
from .handlers import router
from .http_session import UrllibProxySession
from .storage import SQLiteStorage

COMMANDS = [
    BotCommand(command="app", description="📱 Открыть приложение"),
    BotCommand(command="add", description="Добавить товар"),
    BotCommand(command="soon", description="Что уценить / списать"),
    BotCommand(command="list", description="Все товары на учёте"),
    BotCommand(command="show", description="Карточка товара: /show N"),
    BotCommand(command="find", description="Найти по штрихкоду"),
    BotCommand(command="writeoff", description="Отметить списание: /writeoff N"),
    BotCommand(command="sold", description="Отметить продажу: /sold N"),
    BotCommand(command="backup", description="Резервная копия сейчас"),
    BotCommand(command="check", description="Проверить сроки сейчас"),
    BotCommand(command="cancel", description="Отменить добавление"),
    BotCommand(command="help", description="Справка"),
]


class StoresMiddleware(BaseMiddleware):
    """Бот работает только в подключённых магазинах (группах). Остальное:
    - в неподключённой группе — только команды подключения (/connect, /start, /help, /id);
    - в личном чате — служебные команды (резервные копии, владелец, список магазинов);
      права проверяет сам обработчик."""

    GROUP_FREE = ("/connect", "/start", "/help", "/id")
    PRIVATE_COMMANDS = ("/start", "/help", "/backup_here", "/backup", "/id", "/owner", "/stores")
    PRIVATE_CALLBACKS = ("store_ok:", "store_no:")

    def __init__(self, db: Database):
        self.db = db

    async def __call__(self, handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
                       event: TelegramObject, data: dict[str, Any]) -> Any:
        if isinstance(event, Message):
            text = event.text or ""
            if event.chat.type == "private":
                return await handler(event, data) if text.startswith(self.PRIVATE_COMMANDS) else None
            if await self.db.get_store(event.chat.id):
                return await handler(event, data)
            return await handler(event, data) if text.startswith(self.GROUP_FREE) else None
        if isinstance(event, CallbackQuery) and event.message:
            if event.message.chat.type == "private":
                return await handler(event, data) if (event.data or "").startswith(self.PRIVATE_CALLBACKS) else None
            return await handler(event, data) if await self.db.get_store(event.message.chat.id) else None
        return await handler(event, data)


def make_bot(cfg: Config) -> Bot:
    session = UrllibProxySession(cfg.proxy) if cfg.proxy else AiohttpSession()
    return Bot(cfg.bot_token, session=session,
               default=DefaultBotProperties(parse_mode=ParseMode.HTML))


async def make_db(cfg: Config) -> Database:
    db = Database(cfg.db_path)
    await db.init()
    await db.ensure_stores(cfg.allowed_chat_ids)
    return db


async def make_dispatcher(cfg: Config, db: Database) -> Dispatcher:
    storage = SQLiteStorage(cfg.db_path)
    await storage.init()
    dp = Dispatcher(storage=storage, cfg=cfg, db=db)
    dp.message.outer_middleware(StoresMiddleware(db))
    dp.callback_query.outer_middleware(StoresMiddleware(db))
    dp.include_router(router)
    return dp
