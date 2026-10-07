import logging

from aiogram import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from ...config import Settings
from ...domain.profiles import get_profile
from ...services.delivery import escape_html
from ...services.health import check_health
from ...services.runner import ResearchRunner
from ..keyboards import get_profiles_keyboard
from ..texts import HELP_MESSAGE, START_MESSAGE

logger = logging.getLogger("researchlab-handlers-base")
router = Router()


@router.message(Command("start"))
async def cmd_start(message: Message, settings: Settings, user_configs: dict):
    user_id = message.from_user.id
    cfg = user_configs.setdefault(user_id, {})
    current_profile_id = cfg.get("profile", settings.default_research_profile)
    profile = get_profile(current_profile_id)

    text = START_MESSAGE.format(
        profile_title=escape_html(profile["title"]),
        profile_desc=escape_html(profile["short_desc"])
    )
    await message.reply(text, parse_mode="HTML")


@router.message(Command("help"))
async def cmd_help(message: Message):
    await message.reply(HELP_MESSAGE, parse_mode="HTML")


@router.message(Command("profile", "profiles"))
async def cmd_profiles(message: Message, settings: Settings, user_configs: dict):
    user_id = message.from_user.id
    cfg = user_configs.setdefault(user_id, {})
    current_profile_id = cfg.get("profile", settings.default_research_profile)
    profile = get_profile(current_profile_id)

    focus_text = "\n".join(f"• {escape_html(f)}" for f in profile["focus_areas"])
    text = (
        f"🎯 <b>Текущий профиль: {escape_html(profile['title'])}</b>\n"
        f"<i>{escape_html(profile['name'])}</i>\n\n"
        f"<b>Описание:</b> {escape_html(profile['short_desc'])}\n\n"
        f"<b>Фокус анализа:</b>\n{focus_text}\n\n"
        f"<i>Выберите профиль для будущих исследований:</i>"
    )
    await message.reply(text, reply_markup=get_profiles_keyboard(current_profile_id), parse_mode="HTML")


@router.message(Command("status"))
async def cmd_status(message: Message, settings: Settings, runner: ResearchRunner):
    status_msg = await message.reply("⏳ Опрашиваю компоненты исследовательской лаборатории...", parse_mode="HTML")

    has_active = len(runner.active_tasks) > 0
    health = await check_health(
        ollama_base_url=settings.ollama_base_url,
        fast_model=settings.fast_llm_model,
        smart_model=settings.smart_llm_model,
        embed_model=settings.ollama_embedding_model,
        tavily_api_key=settings.tavily_api_key,
        gptr_http_url=settings.gptr_http_url,
        my_docs_dir=settings.my_docs_dir,
        outputs_dir=settings.outputs_dir,
        has_active_tasks=has_active
    )

    models_block = "\n".join(health.models_status) if health.models_status else "• Модели не обнаружены"
    text = (
        f"🔬 <b>Статус Local Autonomous Research Lab:</b>\n\n"
        f"🧠 <b>GPU-сервер Ollama:</b> {health.ollama_status}\n"
        f"{models_block}\n\n"
        f"🔎 <b>Поисковый движок (Tavily API):</b> {health.tavily_status}\n"
        f"🌐 <b>GPT-Researcher Ядро:</b> {health.gptr_status}\n\n"
        f"📁 <b>Документов в my-docs/:</b> {health.docs_count}\n"
        f"📄 <b>Сохраненных отчетов в outputs/:</b> {health.outputs_count}"
    )
    await status_msg.edit_text(text, parse_mode="HTML")


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext, runner: ResearchRunner):
    user_id = message.from_user.id
    if runner.is_running(user_id):
        await runner.cancel(user_id)
        await state.clear()
        await message.reply("🛑 Исследование успешно остановлено.")
    else:
        await state.clear()
        await message.reply("В данный момент активных исследований нет.")
