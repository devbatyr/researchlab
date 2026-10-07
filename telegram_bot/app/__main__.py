import asyncio
import logging
import os
import sys

from aiogram import Bot, Dispatcher

from .bot.handlers import get_main_router
from .bot.middlewares.auth import AuthMiddleware
from .config import get_settings
from .services.gptr_client import GPTRClient
from .services.runner import ResearchRunner

logger = logging.getLogger("researchlab-app")


async def main() -> None:
    settings = get_settings()

    logging.basicConfig(
        level=getattr(logging, settings.logging_level.upper(), logging.INFO),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )

    if not settings.telegram_bot_token:
        logger.critical("Cannot start bot: TELEGRAM_BOT_TOKEN is missing!")
        sys.exit(1)

    os.makedirs(settings.outputs_dir, exist_ok=True)
    os.makedirs(settings.my_docs_dir, exist_ok=True)

    if not settings.telegram_allowed_user_ids:
        logger.warning("TELEGRAM_ALLOWED_USER_IDS is empty! Access will be DENIED for all users.")

    gptr_client = GPTRClient(
        ws_url=settings.gptr_ws_url,
        idle_timeout_s=settings.run_idle_timeout_s,
        total_timeout_s=settings.run_total_timeout_s,
        max_size_mb=settings.ws_max_size_mb
    )

    runner = ResearchRunner(
        settings=settings,
        gptr_client=gptr_client
    )

    bot = Bot(token=settings.telegram_bot_token)
    dp = Dispatcher()

    store = None
    if settings.database_url:
        try:
            from .services.store import StoreService
            store = StoreService(settings.database_url)
            interrupted = await store.mark_interrupted()
            if interrupted:
                logger.warning("Found and marked %d interrupted runs from previous bot run.", len(interrupted))
                for irun in interrupted:
                    if irun.status_msg_id and irun.chat_id:
                        try:
                            await bot.edit_message_text(
                                chat_id=irun.chat_id,
                                message_id=irun.status_msg_id,
                                text="⚠️ <b>Бот перезапускался, прогон прерван.</b>",
                                parse_mode="HTML"
                            )
                        except Exception as e:
                            logger.debug("Could not edit status message for interrupted run %s: %e", irun.run_id, e)
        except Exception as e:
            logger.error("Failed to initialize database store: %s", e, exc_info=True)
            store = None

    # Context dependencies
    dp["settings"] = settings
    dp["runner"] = runner
    dp["store"] = store
    dp["user_configs"] = {}

    # Middlewares
    auth_middleware = AuthMiddleware(settings=settings)
    dp.message.outer_middleware.register(auth_middleware)
    dp.callback_query.outer_middleware.register(auth_middleware)

    # Routers
    dp.include_router(get_main_router())

    async def on_shutdown(bot: Bot) -> None:
        logger.info("Bot is shutting down. Gracefully interrupting active runs...")
        await runner.shutdown()
        if store:
            await store.close()

    dp.shutdown.register(on_shutdown)

    logger.info("Starting Telegram Bot long-polling...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
