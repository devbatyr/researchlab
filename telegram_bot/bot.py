import os
import sys
import json
import time
import uuid
import re
import asyncio
import logging
import traceback
from html import escape
from typing import Dict, Any, Optional, List

import aiohttp
import websockets
from organizer import organize_research_task
from profiles import (
    get_profile,
    get_all_profiles,
    DEFAULT_PROFILE_ID,
    detect_language
)
from aiogram import Bot, Dispatcher, F, BaseMiddleware
from aiogram.exceptions import TelegramRetryAfter
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    FSInputFile,
    CallbackQuery,
    Message,
    TelegramObject
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("researchlab-bot")

# Custom Exceptions for validation
class BackendError(Exception):
    pass


class BackendDisconnected(Exception):
    pass


# Helper to truncate text to n chars
def clip(text: str, n: int) -> str:
    if not text:
        return ""
    return text[:n] if len(text) > n else text


# Environment configuration
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
ALLOWED_USERS_RAW = os.getenv("TELEGRAM_ALLOWED_USER_IDS", "").strip()
ALLOWED_USER_IDS = (
    {int(uid.strip()) for uid in ALLOWED_USERS_RAW.split(",") if uid.strip().isdigit()}
    if ALLOWED_USERS_RAW
    else set()
)

GPTR_WS_URL = os.getenv("GPTR_WS_URL", "ws://researchlab-gpt-researcher:8000/ws")
GPTR_HTTP_URL = os.getenv("GPTR_HTTP_URL", "http://researchlab-gpt-researcher:8000")
OUTPUTS_DIR = os.getenv("OUTPUTS_DIR", "/app/outputs")
MY_DOCS_DIR = os.getenv("MY_DOCS_DIR", "/app/my-docs")

RUN_IDLE_TIMEOUT_S = float(os.getenv("RUN_IDLE_TIMEOUT_S", "1800"))
RUN_TOTAL_TIMEOUT_S = float(os.getenv("RUN_TOTAL_TIMEOUT_S", "14400"))
MAX_CONCURRENT_RUNS = int(os.getenv("MAX_CONCURRENT_RUNS", "1"))
MIN_REPORT_CHARS = int(os.getenv("MIN_REPORT_CHARS", "500"))

ALLOWED_DOC_EXTENSIONS = {".pdf", ".md", ".txt", ".docx", ".csv"}
MAX_DOC_SIZE_BYTES = 20 * 1024 * 1024  # 20 MB

os.makedirs(OUTPUTS_DIR, exist_ok=True)
os.makedirs(MY_DOCS_DIR, exist_ok=True)

if not ALLOWED_USER_IDS:
    logger.warning("TELEGRAM_ALLOWED_USER_IDS is empty! Access will be DENIED for all users.")

# FSM States
class ResearchFlow(StatesGroup):
    configuring = State()
    running = State()


# Concurrency control & run tracking
RUN_SEMAPHORE = asyncio.Semaphore(MAX_CONCURRENT_RUNS)
waiting_queue: List[int] = []

active_tasks: Dict[int, asyncio.Task] = {}
active_run_info: Dict[int, Dict[str, Any]] = {}
user_configs: Dict[int, Dict[str, Any]] = {}
is_shutting_down: bool = False


# Auth Middleware (Outer)
class AuthMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: TelegramObject, data: dict):
        user = getattr(event, "from_user", None)
        user_id = user.id if user else None

        if not user_id or not ALLOWED_USER_IDS or user_id not in ALLOWED_USER_IDS:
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


# Keyboard generators
def get_profiles_keyboard(current_profile_id: str) -> InlineKeyboardMarkup:
    kb = []
    for p in get_all_profiles():
        is_active = (p["id"] == current_profile_id)
        mark = "✅ " if is_active else ""
        kb.append([
            InlineKeyboardButton(
                text=f"{mark}{p['title']}",
                callback_data=f"set_profile_{p['id']}"
            )
        ])
    kb.append([
        InlineKeyboardButton(
            text="« Назад к параметрам",
            callback_data="back_to_config"
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=kb)


REPORT_TYPE_LABELS = {
    "detailed_report": "Detailed 📚 (Глубокий анализ)",
    "research_report": "Summary ⚡ (Быстрая выжимка)",
    "outline_report": "Outline 📝 (План)"
}

TONE_LABELS = {
    "Analytical": "Analytical 🔬",
    "Objective": "Objective ⚖️",
    "Critical": "Critical 🛡",
    "Explanatory": "Explanatory 💡"
}

SOURCE_LABELS = {
    "web": "The Web 🌍",
    "my_docs": "My Docs (RAG) 📁"
}


def get_config_keyboard(user_id: int) -> InlineKeyboardMarkup:
    cfg = user_configs.get(user_id, {
        "profile": DEFAULT_PROFILE_ID,
        "report_type": "detailed_report",
        "tone": "Analytical",
        "report_source": "web"
    })

    current_profile_id = cfg.get("profile", DEFAULT_PROFILE_ID)
    current_profile = get_profile(current_profile_id)
    current_type = cfg.get("report_type", "detailed_report")
    current_tone = cfg.get("tone", "Analytical")
    current_source = cfg.get("report_source", "web")

    kb = [
        [
            InlineKeyboardButton(
                text=f"🎯 Профиль: {current_profile['title']}",
                callback_data="menu_profiles"
            )
        ],
        [
            InlineKeyboardButton(
                text=f"📊 Тип: {REPORT_TYPE_LABELS.get(current_type, current_type)}",
                callback_data="cycle_type"
            )
        ],
        [
            InlineKeyboardButton(
                text=f"🎭 Тон: {TONE_LABELS.get(current_tone, current_tone)}",
                callback_data="cycle_tone"
            )
        ],
        [
            InlineKeyboardButton(
                text=f"🌐 Источник: {SOURCE_LABELS.get(current_source, current_source)}",
                callback_data="cycle_source"
            )
        ],
        [
            InlineKeyboardButton(
                text="🚀 Начать исследование",
                callback_data="start_research"
            ),
            InlineKeyboardButton(
                text="❌ Отмена",
                callback_data="cancel_config"
            )
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=kb)


dp = Dispatcher(storage=MemoryStorage())
dp.message.outer_middleware(AuthMiddleware())
dp.callback_query.outer_middleware(AuthMiddleware())


@dp.message(CommandStart())
async def cmd_start(message: Message):
    await message.reply(
        "🔬 <b>Local Autonomous Research Lab Bot</b>\n\n"
        "Я автономный научный ассистент на базе <b>DeepSeek-R1 (14B)</b>, <b>Qwen 2.5/3.5</b> и <b>Tavily Search API</b>.\n\n"
        "<b>Как запустить исследование:</b>\n"
        "1. Просто отправьте мне тему или вопрос сообщением.\n"
        "2. Выберите исследовательский профиль (Systems, Hardware, Local AI, Due Diligence, General) и параметры отчета.\n"
        "3. Нажмите <b>«Начать исследование»</b>.\n\n"
        "<b>Команды:</b>\n"
        "/profile — выбор и настройка исследовательского профиля\n"
        "/status — проверка связи с Ollama, поисковиком и GPU\n"
        "/cancel — остановить активное исследование\n"
        "/help — справка и подсказки",
        parse_mode="HTML"
    )


@dp.message(Command("profile"))
async def cmd_profile(message: Message):
    user_id = message.from_user.id
    cfg = user_configs.setdefault(user_id, {})
    current_profile_id = cfg.get("profile", DEFAULT_PROFILE_ID)
    profile = get_profile(current_profile_id)

    focus_text = "\n".join(f"• {escape(f)}" for f in profile["focus_areas"])
    text = (
        f"🎯 <b>Текущий профиль: {escape(profile['title'])}</b>\n"
        f"<i>{escape(profile['name'])}</i>\n\n"
        f"<b>Описание:</b> {escape(profile['short_desc'])}\n\n"
        f"<b>Фокус анализа:</b>\n{focus_text}\n\n"
        f"<i>Выберите профиль для будущих исследований:</i>"
    )
    await message.reply(text, reply_markup=get_profiles_keyboard(current_profile_id), parse_mode="HTML")


@dp.message(Command("help"))
async def cmd_help(message: Message):
    await message.reply(
        "💡 <b>Подсказки для наилучшего качества отчетов:</b>\n\n"
        "• <b>Тема:</b> формулируйте конкретные вопросы (например: <i>«Архитектура DeepSeek-V3 vs LLaMA 3.1: сравнение MLA и RoPE»</i>).\n"
        "• <b>Detailed Report:</b> собирает глубокий структурированный документ на 10+ страниц.\n"
        "• <b>Summary Report:</b> экспресс-выжимка за 2-3 минуты.\n"
        "• <b>Файлы:</b> по окончании исследования я отправляю готовые <b>PDF, DOCX и Markdown</b> прямо сюда в чат!",
        parse_mode="HTML"
    )


@dp.message(Command("status"))
async def cmd_status(message: Message):
    status_msg = await message.reply("⏳ Опрашиваю компоненты исследовательской лаборатории...", parse_mode="HTML")

    ollama_url = os.getenv("OLLAMA_BASE_URL", "http://192.168.1.20:11434")
    fast_model = os.getenv("FAST_LLM_MODEL", "qwen3.5:9b")
    smart_model = os.getenv("SMART_LLM_MODEL", "deepseek-r1:14b")
    embed_model = os.getenv("OLLAMA_EMBEDDING_MODEL", "nomic-embed-text")
    tavily_key = os.getenv("TAVILY_API_KEY", "").strip()

    ollama_status = "❌ Недоступен"
    models_status = []
    search_status = "❌ Недоступен"
    gptr_status = "❌ Недоступен"

    timeout = aiohttp.ClientTimeout(total=5)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        # Check Ollama
        try:
            async with session.get(f"{ollama_url}/api/tags") as resp:
                if resp.status == 200:
                    ollama_status = "✅ Онлайн"
                    data = await resp.json()
                    model_names = [m.get("name", "") for m in data.get("models", [])]
                    for target in [smart_model, fast_model, embed_model]:
                        found = any(m.startswith(target) for m in model_names)
                        status_str = "✅ Готов" if found else "⚠️ Не найдена"
                        models_status.append(f"• <code>{escape(target)}</code>: {status_str}")
        except Exception as e:
            ollama_status = f"❌ Ошибка: {escape(clip(str(e), 200))}"

        # Check Tavily without search query
        if tavily_key:
            search_status = "✅ Ключ TAVILY_API_KEY сконфигурирован"
        else:
            search_status = "⚠️ Ключ TAVILY_API_KEY не задан"

        # Check GPT-Researcher
        try:
            async with session.get(f"{GPTR_HTTP_URL}/docs") as resp:
                if resp.status == 200:
                    gptr_status = "✅ Онлайн"
                else:
                    gptr_status = f"⚠️ HTTP {resp.status}"
        except Exception as e:
            if any(not t.done() for t in active_tasks.values() if hasattr(t, "done")):
                gptr_status = "⏳ Занято генерацией (активная задача)"
            else:
                gptr_status = f"❌ {escape(clip(str(e), 200))}"

    docs_count = len([f for f in os.listdir(MY_DOCS_DIR) if os.path.isfile(os.path.join(MY_DOCS_DIR, f))])
    outputs_count = len([f for f in os.listdir(OUTPUTS_DIR) if os.path.isfile(os.path.join(OUTPUTS_DIR, f))])

    models_block = "\n".join(models_status) if models_status else "• Модели не обнаружены"

    text = (
        f"🔬 <b>Статус Local Autonomous Research Lab:</b>\n\n"
        f"🧠 <b>GPU-сервер Ollama:</b> {ollama_status}\n"
        f"{models_block}\n\n"
        f"🔎 <b>Поисковый движок (Tavily API):</b> {search_status}\n"
        f"🌐 <b>GPT-Researcher Ядро:</b> {gptr_status}\n\n"
        f"📁 <b>Документов в my-docs/:</b> {docs_count}\n"
        f"📄 <b>Сохраненных отчетов в outputs/:</b> {outputs_count}"
    )

    await status_msg.edit_text(text, parse_mode="HTML")


@dp.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext):
    user_id = message.from_user.id
    task = active_tasks.get(user_id)
    if task and not task.done():
        task.cancel()
        try:
            await asyncio.wait({task}, timeout=10)
        except Exception:
            pass
        active_tasks.pop(user_id, None)
        active_run_info.pop(user_id, None)
        await state.clear()
        await message.reply("🛑 Исследование успешно остановлено.")
    else:
        await state.clear()
        await message.reply("В данный момент активных исследований нет.")


@dp.message(F.document)
async def handle_document(message: Message, bot: Bot):
    doc = message.document
    raw_name = doc.file_name or f"doc_{int(time.time())}.txt"
    filename = os.path.basename(raw_name)

    base, ext = os.path.splitext(filename)
    ext = ext.lower()

    if ext not in ALLOWED_DOC_EXTENSIONS:
        allowed_list = ", ".join(sorted(ALLOWED_DOC_EXTENSIONS))
        await message.reply(
            f"❌ Неподдерживаемый формат файла (<code>{escape(ext)}</code>).\n"
            f"Разрешены: {allowed_list}",
            parse_mode="HTML"
        )
        return

    if (doc.file_size or 0) > MAX_DOC_SIZE_BYTES:
        await message.reply("❌ Размер файла превышает допустимый лимит 20 MB.", parse_mode="HTML")
        return

    clean_base = re.sub(r"[^\w.\- ]", "_", base).strip()
    if not clean_base:
        clean_base = "doc"

    candidate_name = f"{clean_base}{ext}"
    dest_path = os.path.join(MY_DOCS_DIR, candidate_name)
    idx = 1
    while os.path.exists(dest_path):
        candidate_name = f"{clean_base}_{idx}{ext}"
        dest_path = os.path.join(MY_DOCS_DIR, candidate_name)
        idx += 1

    status_msg = await message.reply(f"⏳ Скачиваю <code>{escape(candidate_name)}</code> в базу знаний...", parse_mode="HTML")
    try:
        file = await bot.get_file(doc.file_id)
        await bot.download_file(file.file_path, dest_path)
        await status_msg.edit_text(
            f"✅ Файл <b>{escape(candidate_name)}</b> сохранен в локальную базу знаний <code>my-docs/</code>!\n\n"
            f"Теперь вы можете отправить тему для исследования и выбрать источник <b>«My Docs (RAG) 📁»</b>.",
            parse_mode="HTML"
        )
    except Exception as e:
        logger.error(f"Failed to download doc: {e}")
        await status_msg.edit_text(f"❌ Ошибка при сохранении файла: {escape(clip(str(e), 500))}")


@dp.message(F.text & ~F.text.startswith("/"))
async def handle_query(message: Message, state: FSMContext):
    user_id = message.from_user.id

    if user_id in active_tasks and not active_tasks[user_id].done():
        await message.reply("⚠️ У вас уже запущено исследование! Дождитесь окончания или отмените его командой /cancel.")
        return

    query = message.text.strip()
    prev_cfg = user_configs.get(user_id, {})
    prev_profile = prev_cfg.get("profile", DEFAULT_PROFILE_ID)
    prev_report_type = prev_cfg.get("report_type", "detailed_report")
    prev_tone = prev_cfg.get("tone", "Analytical")
    prev_source = prev_cfg.get("report_source", "web")
    user_configs[user_id] = {
        "query": query,
        "profile": prev_profile,
        "report_type": prev_report_type,
        "tone": prev_tone,
        "report_source": prev_source
    }

    await state.set_state(ResearchFlow.configuring)
    profile = get_profile(prev_profile)
    await message.reply(
        f"🎯 <b>Тема исследования:</b>\n<i>«{escape(query)}»</i>\n\n"
        f"Профиль: <b>{escape(profile['title'])}</b>\n"
        f"Настройте параметры ниже и нажмите <b>«Начать исследование»</b>:",
        reply_markup=get_config_keyboard(user_id),
        parse_mode="HTML"
    )


@dp.callback_query(F.data == "menu_profiles")
async def cb_menu_profiles(callback: CallbackQuery):
    user_id = callback.from_user.id
    cfg = user_configs.setdefault(user_id, {})
    current_profile_id = cfg.get("profile", DEFAULT_PROFILE_ID)

    text = (
        "🎯 <b>Выберите исследовательский профиль:</b>\n\n"
        "🏛 <b>Systems & Data Eng</b> — изолированные подсистемы, СУБД, очереди, ядро Linux, io_uring, лимиты и узкие места.\n\n"
        "🔌 <b>Hardware & Embedded</b> — радиопротоколы (Sub-1GHz), чипы (ESP32/CC1101), SPI/I2C/UART, даташиты, распиновки.\n\n"
        "🧠 <b>Local AI & Runtimes</b> — архитектуры сетей (MLA/MoE), квантование, KV-кэш, llama.cpp, vLLM, Ollama.\n\n"
        "🔍 <b>Tech Due Diligence</b> — аудит оборудования перед покупкой, кинематика, схемотехника, надежность, ремонтопригодность.\n\n"
        "🔬 <b>General Deep</b> — универсальный строгий инженерно-научный ресерч.\n\n"
        "<i>Нажмите на нужный профиль:</i>"
    )
    await callback.message.edit_text(text, reply_markup=get_profiles_keyboard(current_profile_id), parse_mode="HTML")
    await callback.answer()


@dp.callback_query(F.data.startswith("set_profile_"))
async def cb_set_profile(callback: CallbackQuery):
    user_id = callback.from_user.id
    profile_id = callback.data.replace("set_profile_", "")
    cfg = user_configs.setdefault(user_id, {})
    cfg["profile"] = profile_id
    profile = get_profile(profile_id)
    query = cfg.get("query", "")

    if query:
        text = (
            f"🎯 <b>Тема исследования:</b>\n<i>«{escape(query)}»</i>\n\n"
            f"Выбран профиль: <b>{escape(profile['title'])}</b>\n"
            f"Настройте параметры ниже и нажмите <b>«Начать исследование»</b>:"
        )
        await callback.message.edit_text(text, reply_markup=get_config_keyboard(user_id), parse_mode="HTML")
    else:
        text = (
            f"✅ Профиль по умолчанию изменен на: <b>{escape(profile['title'])}</b>\n\n"
            f"<i>{escape(profile['short_desc'])}</i>\n\n"
            "Отправьте мне любую тему для запуска исследования."
        )
        await callback.message.edit_text(text, parse_mode="HTML")
    await callback.answer(f"Выбран профиль: {profile['title']}")


@dp.callback_query(F.data == "back_to_config")
async def cb_back_to_config(callback: CallbackQuery):
    user_id = callback.from_user.id
    cfg = user_configs.setdefault(user_id, {})
    query = cfg.get("query", "Исследование")
    profile = get_profile(cfg.get("profile", DEFAULT_PROFILE_ID))
    text = (
        f"🎯 <b>Тема исследования:</b>\n<i>«{escape(query)}»</i>\n\n"
        f"Профиль: <b>{escape(profile['title'])}</b>\n"
        f"Настройте параметры ниже и нажмите <b>«Начать исследование»</b>:"
    )
    await callback.message.edit_text(text, reply_markup=get_config_keyboard(user_id), parse_mode="HTML")
    await callback.answer()


@dp.callback_query(F.data == "cycle_type")
async def cb_cycle_type(callback: CallbackQuery):
    user_id = callback.from_user.id
    cfg = user_configs.setdefault(user_id, {})
    types_cycle = ["detailed_report", "research_report", "outline_report"]
    cur = cfg.get("report_type", "detailed_report")
    idx = (types_cycle.index(cur) + 1) % len(types_cycle) if cur in types_cycle else 0
    cfg["report_type"] = types_cycle[idx]
    await callback.message.edit_reply_markup(reply_markup=get_config_keyboard(user_id))
    label = REPORT_TYPE_LABELS.get(cfg["report_type"], cfg["report_type"])
    await callback.answer(f"Выбран: {label}")


@dp.callback_query(F.data == "cycle_tone")
async def cb_cycle_tone(callback: CallbackQuery):
    user_id = callback.from_user.id
    cfg = user_configs.setdefault(user_id, {})
    tones_cycle = ["Analytical", "Objective", "Critical", "Explanatory"]
    cur = cfg.get("tone", "Analytical")
    idx = (tones_cycle.index(cur) + 1) % len(tones_cycle) if cur in tones_cycle else 0
    cfg["tone"] = tones_cycle[idx]
    await callback.message.edit_reply_markup(reply_markup=get_config_keyboard(user_id))
    await callback.answer()


@dp.callback_query(F.data == "cycle_source")
async def cb_cycle_source(callback: CallbackQuery):
    user_id = callback.from_user.id
    cfg = user_configs.setdefault(user_id, {})
    sources_cycle = ["web", "my_docs"]
    cur = cfg.get("report_source", "web")
    idx = (sources_cycle.index(cur) + 1) % len(sources_cycle) if cur in sources_cycle else 0
    cfg["report_source"] = sources_cycle[idx]
    await callback.message.edit_reply_markup(reply_markup=get_config_keyboard(user_id))
    await callback.answer()


@dp.callback_query(F.data == "cancel_config")
async def cb_cancel_config(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("❌ Исследование отменено.")
    await callback.answer()


@dp.callback_query(F.data == "start_research")
async def cb_start_research(callback: CallbackQuery, state: FSMContext, bot: Bot):
    user_id = callback.from_user.id
    if user_id in active_tasks and not active_tasks[user_id].done():
        await callback.answer("⚠️ У вас уже запущено исследование! Дождитесь его окончания или отмените через /cancel.", show_alert=True)
        return

    cfg = user_configs.get(user_id)
    if not cfg or not cfg.get("query"):
        await callback.answer("Ошибка: тема не найдена. Отправьте тему заново.", show_alert=True)
        return

    # Immediately remove inline keyboard to prevent any further clicks
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception as e:
        logger.debug(f"Could not clear reply markup: {e}")

    # Set placeholder future to block concurrent clicks during text edit / task setup
    placeholder = asyncio.Future()
    active_tasks[user_id] = placeholder

    try:
        await state.set_state(ResearchFlow.running)
        query = cfg["query"]
        profile_id = cfg.get("profile", DEFAULT_PROFILE_ID)
        profile = get_profile(profile_id)
        report_type = cfg.get("report_type", "detailed_report")
        type_label = REPORT_TYPE_LABELS.get(report_type, report_type)
        tone = cfg.get("tone", "Analytical")
        report_source = cfg.get("report_source", "web")

        status_msg = await callback.message.edit_text(
            f"🚀 <b>Исследование запущено!</b>\n"
            f"📌 <b>Тема:</b> <i>«{escape(query)}»</i>\n"
            f"🎯 <b>Профиль:</b> {escape(profile['title'])}\n"
            f"📊 <b>Режим:</b> {type_label} | 🎭 <b>Тон:</b> {tone}\n\n"
            f"⏳ <i>Инициализация мультиагентного ядра...</i>",
            parse_mode="HTML"
        )
        await callback.answer()

        task = asyncio.create_task(
            run_research_ws(
                user_id=user_id,
                bot=bot,
                chat_id=callback.message.chat.id,
                status_msg_id=status_msg.message_id,
                query=query,
                profile_id=profile_id,
                report_type=report_type,
                tone=tone,
                report_source=report_source,
                state=state
            )
        )
        active_tasks[user_id] = task
        active_run_info[user_id] = {
            "task": task,
            "chat_id": callback.message.chat.id,
            "status_msg_id": status_msg.message_id,
            "query": query
        }
    except Exception:
        active_tasks.pop(user_id, None)
        active_run_info.pop(user_id, None)
        raise


async def run_research_ws(
    user_id: int,
    bot: Bot,
    chat_id: int,
    status_msg_id: int,
    query: str,
    profile_id: str,
    report_type: str,
    tone: str,
    report_source: str,
    state: FSMContext
):
    lang = detect_language(query)
    profile = get_profile(profile_id, language=lang)
    last_edit_time = 0.0
    last_status_text = ""
    file_paths: Dict[str, str] = {}
    path_received = False

    # Check semaphore / queue
    if RUN_SEMAPHORE.locked():
        waiting_queue.append(user_id)
        queue_pos = len(waiting_queue)
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=status_msg_id,
                text=(
                    f"⏳ <b>В очереди</b> (перед вами: {queue_pos - 1})\n"
                    f"📌 <b>Тема:</b> <i>«{escape(query)}»</i>\n\n"
                    f"Ожидание освобождения ресурсов GPU..."
                ),
                parse_mode="HTML"
            )
        except Exception as e:
            logger.debug(f"Failed to edit queue status: {e}")

    start_payload = {
        "task": query,
        "report_type": report_type,
        "report_source": report_source,
        "source_urls": [],
        "document_urls": [],
        "tone": tone,
        "query_domains": [],
        "headers": {
            "profile_id": profile["id"],
            "language": lang,
            "agent_name": profile["agent_name"],
            "agent_role_prompt": profile["role_prompt"],
            "subquery_guidance": profile["subquery_guidance"],
            "report_instructions": profile["report_instructions"]
        }
    }

    try:
        async with RUN_SEMAPHORE:
            if user_id in waiting_queue:
                waiting_queue.remove(user_id)
                try:
                    await bot.edit_message_text(
                        chat_id=chat_id,
                        message_id=status_msg_id,
                        text=(
                            f"🚀 <b>Исследование начато!</b>\n"
                            f"📌 <b>Тема:</b> <i>«{escape(query)}»</i>\n"
                            f"🎯 <b>Профиль:</b> {escape(profile['title'])}\n\n"
                            f"⏳ <i>Подключение к ядру...</i>"
                        ),
                        parse_mode="HTML"
                    )
                except Exception as e:
                    logger.debug(f"Failed to edit queue release status: {e}")

            async with asyncio.timeout(RUN_TOTAL_TIMEOUT_S):
                async with websockets.connect(
                    GPTR_WS_URL,
                    max_size=50 * 1024 * 1024,
                    ping_interval=None,
                    close_timeout=120
                ) as ws:
                    await ws.send(f"start {json.dumps(start_payload)}")

                    while True:
                        try:
                            message = await asyncio.wait_for(ws.recv(), timeout=RUN_IDLE_TIMEOUT_S)
                        except asyncio.TimeoutError:
                            raise BackendError(
                                f"Превышен idle-таймаут ожидания данных от ядра ({int(RUN_IDLE_TIMEOUT_S)} с)"
                            )
                        except websockets.exceptions.ConnectionClosed as cc:
                            raise BackendDisconnected(
                                f"Соединение с ядром закрыто (код: {cc.code}, причина: {cc.reason or 'не указана'})"
                            )

                        now = time.time()
                        try:
                            data = json.loads(message)
                        except Exception:
                            continue

                        msg_type = data.get("type")

                        if msg_type == "error":
                            error_out = data.get("output", "Неизвестная ошибка бэкенда")
                            raise BackendError(str(error_out))

                        elif msg_type == "logs":
                            output = data.get("output", "")
                            if output:
                                clipped_output = clip(output, 3500)
                                new_text = (
                                    f"🔬 <b>Идет исследование:</b>\n"
                                    f"<i>«{escape(query)}»</i>\n\n"
                                    f"🎯 <b>Профиль:</b> {escape(profile['title'])}\n"
                                    f"🔄 <b>Текущий шаг:</b>\n{escape(clipped_output)}"
                                )
                                is_milestone = any(k in output.lower() for k in [
                                    "starting", "planning", "writing", "subtopic", "generating"
                                ])
                                if new_text != last_status_text and (is_milestone or (now - last_edit_time >= 4.0)):
                                    try:
                                        await bot.edit_message_text(
                                            chat_id=chat_id,
                                            message_id=status_msg_id,
                                            text=new_text,
                                            parse_mode="HTML"
                                        )
                                        last_status_text = new_text
                                        last_edit_time = now
                                    except TelegramRetryAfter as e:
                                        logger.warning(f"Telegram retry-after: wait {e.retry_after}s")
                                        await asyncio.sleep(e.retry_after)
                                    except Exception as e:
                                        logger.debug(f"Status edit failed: {e}")

                        elif msg_type == "path":
                            file_paths = data.get("output", {})
                            path_received = True
                            break

                if not path_received or not file_paths:
                    raise BackendDisconnected("Соединение завершено без получения файлов отчета (сообщение 'path' не получено)")

                # Organize generated files
                run_id = uuid.uuid4().hex[:6]
                organized_files = {}
                try:
                    organized_files = await asyncio.to_thread(
                        organize_research_task, query, file_paths, OUTPUTS_DIR, run_id
                    )
                except Exception as e:
                    logger.error(f"Error organizing research output: {e}")

                if not organized_files or "md" not in organized_files:
                    await bot.edit_message_text(
                        chat_id=chat_id,
                        message_id=status_msg_id,
                        text=(
                            f"❌ <b>Ошибка сохранения файлов отчёта на сервере</b>\n"
                            f"📌 <b>Тема:</b> <i>«{escape(query)}»</i>\n\n"
                            f"Не удалось переместить файлы отчёта в директорию <code>outputs/</code>. "
                            f"Проверьте дисковое пространство и права доступа."
                        ),
                        parse_mode="HTML"
                    )
                    return

                # Read Markdown report from organized file
                report_md_path = organized_files.get("md")
                report_md_content = ""
                if report_md_path and os.path.exists(report_md_path):
                    try:
                        def _read():
                            with open(report_md_path, "r", encoding="utf-8") as f:
                                return f.read()
                        report_md_content = await asyncio.to_thread(_read)
                    except Exception as e:
                        logger.error(f"Failed to read report.md: {e}")

                if not report_md_content:
                    await bot.edit_message_text(
                        chat_id=chat_id,
                        message_id=status_msg_id,
                        text=(
                            f"❌ <b>Не удалось прочитать сгенерированный файл отчёта</b>\n"
                            f"📌 <b>Тема:</b> <i>«{escape(query)}»</i>\n\n"
                            f"Файл <code>{escape(os.path.basename(report_md_path or 'report.md'))}</code> пуст или недоступен для чтения."
                        ),
                        parse_mode="HTML"
                    )
                    return

                # Validation of result
                report_len = len(report_md_content.strip())
                if report_len < MIN_REPORT_CHARS:
                    await bot.edit_message_text(
                        chat_id=chat_id,
                        message_id=status_msg_id,
                        text=(
                            f"❌ <b>Модель вернула пустой/неполный отчёт</b>\n"
                            f"📌 <b>Тема:</b> <i>«{escape(query)}»</i>\n\n"
                            f"Размер отчёта: {report_len} символов (минимально допустимо: {MIN_REPORT_CHARS})."
                        ),
                        parse_mode="HTML"
                    )
                    return

                # Success!
                await bot.edit_message_text(
                    chat_id=chat_id,
                    message_id=status_msg_id,
                    text=(
                        f"✅ <b>Исследование завершено!</b>\n"
                        f"📌 <b>Тема:</b> <i>«{escape(query)}»</i>\n"
                        f"🎯 <b>Профиль:</b> {escape(profile['title'])}\n\n"
                        f"📄 Отчёт сформирован и проверен ({report_len} симв.). Отправляю файлы..."
                    ),
                    parse_mode="HTML"
                )

                # Send report preview (plain text)
                preview = clip(report_md_content.strip(), 3500)
                if report_len > 3500:
                    preview += "\n\n[Полный текст отчета прикреплен в файлах ниже...]"
                try:
                    await bot.send_message(
                        chat_id=chat_id,
                        text=f"📋 Выжимка отчета:\n\n{preview}"
                    )
                except Exception as e:
                    logger.warning(f"Could not send preview text: {e}")

                # Send PDF, DOCX, Markdown files
                sent_any = False
                for ext in ["pdf", "docx", "md"]:
                    file_to_send = organized_files.get(ext)
                    if file_to_send and os.path.exists(file_to_send):
                        try:
                            doc = FSInputFile(file_to_send)
                            await bot.send_document(
                                chat_id=chat_id,
                                document=doc,
                                caption=f"📎 Отчет ({ext.upper()}): {os.path.basename(file_to_send)}"
                            )
                            sent_any = True
                        except Exception as e:
                            logger.error(f"Error sending {ext} file: {e}")

                if not sent_any:
                    await bot.send_message(
                        chat_id=chat_id,
                        text="⚠️ Файлы отчета сгенерированы на сервере, но не удалось отправить их в Telegram. Проверьте папку outputs/."
                    )

    except asyncio.CancelledError:
        logger.info(f"Research task for user {user_id} was cancelled.")
        if not is_shutting_down:
            try:
                await bot.edit_message_text(
                    chat_id=chat_id,
                    message_id=status_msg_id,
                    text=f"🛑 <b>Исследование остановлено</b>\n📌 <b>Тема:</b> <i>«{escape(query)}»</i>",
                    parse_mode="HTML"
                )
            except Exception:
                pass
    except (BackendError, BackendDisconnected, TimeoutError, asyncio.TimeoutError) as e:
        err_msg = clip(str(e), 500)
        logger.error(f"Research error for user {user_id}: {type(e).__name__}: {e}")
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=status_msg_id,
                text=(
                    f"❌ <b>Произошла ошибка ({escape(type(e).__name__)}):</b>\n"
                    f"<code>{escape(err_msg)}</code>"
                ),
                parse_mode="HTML"
            )
        except Exception:
            pass
    except Exception as e:
        logger.error(f"Unexpected error during research ws: {e}\n{traceback.format_exc()}")
        err_msg = clip(str(e), 500)
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=status_msg_id,
                text=(
                    f"❌ <b>Непредвиденная ошибка ({escape(type(e).__name__)}):</b>\n"
                    f"<code>{escape(err_msg)}</code>"
                ),
                parse_mode="HTML"
            )
        except Exception:
            pass
    finally:
        if user_id in waiting_queue:
            waiting_queue.remove(user_id)
        active_tasks.pop(user_id, None)
        active_run_info.pop(user_id, None)
        await state.clear()


async def on_shutdown(bot: Bot):
    global is_shutting_down
    is_shutting_down = True
    logger.info("Bot is shutting down. Gracefully interrupting active runs...")
    tasks_to_wait = []
    for user_id, info in list(active_run_info.items()):
        task = info.get("task")
        if task and not task.done():
            task.cancel()
            tasks_to_wait.append(task)
        chat_id = info.get("chat_id")
        status_msg_id = info.get("status_msg_id")
        if chat_id and status_msg_id:
            try:
                await bot.edit_message_text(
                    chat_id=chat_id,
                    message_id=status_msg_id,
                    text="⚠️ <b>Бот перезапускается, прогон прерван.</b>",
                    parse_mode="HTML"
                )
            except Exception:
                pass

    if tasks_to_wait:
        await asyncio.wait(tasks_to_wait, timeout=5.0)


async def main():
    if not BOT_TOKEN:
        logger.critical("Cannot start bot: TELEGRAM_BOT_TOKEN is missing!")
        sys.exit(1)

    bot = Bot(token=BOT_TOKEN)
    dp.shutdown.register(on_shutdown)

    logger.info("Starting Telegram Bot long-polling...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
