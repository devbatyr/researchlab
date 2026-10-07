import logging
from typing import Any, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from ...config import Settings

logger = logging.getLogger("researchlab-auth-middleware")


class AuthMiddleware(BaseMiddleware):
    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Any],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        user = getattr(event, "from_user", None)
        user_id = user.id if user else None

        allowed = self.settings.telegram_allowed_user_ids
        if not user_id or not allowed or user_id not in allowed:
            if isinstance(event, Message):
                await event.reply(
                    f"⛔ Доступ ограничен.\nВаш Telegram ID: <code>{user_id or 'unknown'}</code>\n"
                    f"Добавьте его в <code>TELEGRAM_ALLOWED_USER_IDS</code> в .env",
                    parse_mode="HTML"
                )
            elif isinstance(event, CallbackQuery):
                await event.answer("⛔ Доступ ограничен.", show_alert=True)
            return

        return await handler(event, data)
