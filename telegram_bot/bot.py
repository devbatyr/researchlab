import os
import sys
import json
import time
import asyncio
import logging
import traceback
from typing import Dict, Any, Optional

import aiofiles
import aiohttp
import websockets
from organizer import organize_research_task
from profiles import get_profile, get_all_profiles, DEFAULT_PROFILE_ID, RESEARCH_PROFILES, detect_language
from aiogram import Bot, Dispatcher, F, types

from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    FSInputFile,
    CallbackQuery,
    Message
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("researchlab-bot")

# Environment configuration
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
ALLOWED_USERS_RAW = os.getenv("TELEGRAM_ALLOWED_USER_IDS", "").strip()
ALLOWED_USER_IDS = (
    {int(uid.strip()) for uid in ALLOWED_USERS_RAW.split(",") if uid.strip().isdigit()}
    if ALLOWED_USERS_RAW
    else set()
)

GPTR_WS_URL = os.getenv("GPTR_WS_URL", "ws://researchlab-gpt-researcher:8000/ws")
OUTPUTS_DIR = os.getenv("OUTPUTS_DIR", "/app/outputs")
MY_DOCS_DIR = os.getenv("MY_DOCS_DIR", "/app/my-docs")

os.makedirs(OUTPUTS_DIR, exist_ok=True)
os.makedirs(MY_DOCS_DIR, exist_ok=True)

if not BOT_TOKEN:
    logger.error("TELEGRAM_BOT_TOKEN is not configured! Please provide it in .env.")

# FSM States
class ResearchFlow(StatesGroup):
    configuring = State()
    running = State()

# In-memory store for active research tasks per user
active_tasks: Dict[int, asyncio.Task] = {}
user_configs: Dict[int, Dict[str, Any]] = {}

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



# Security check
def is_authorized(user_id: int) -> bool:
    if not ALLOWED_USER_IDS:
        return True  # If empty, allow anyone (or default open)
    return user_id in ALLOWED_USER_IDS


dp = Dispatcher(storage=MemoryStorage())


@dp.message(CommandStart())
async def cmd_start(message: Message):
    user_id = message.from_user.id
    if not is_authorized(user_id):
        await message.reply(
            f"⛔ Доступ ограничен.\nВаш Telegram ID: <code>{user_id}</code>\n"
            f"Добавьте его в <code>TELEGRAM_ALLOWED_USER_IDS</code> в файле .env",
            parse_mode="HTML"
        )
        return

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
    if not is_authorized(user_id):
        return
    cfg = user_configs.setdefault(user_id, {})
    current_profile_id = cfg.get("profile", DEFAULT_PROFILE_ID)
    profile = get_profile(current_profile_id)

    focus_text = "\n".join(f"• {f}" for f in profile["focus_areas"])
    text = (
        f"🎯 <b>Текущий профиль: {profile['title']}</b>\n"
        f"<i>{profile['name']}</i>\n\n"
        f"<b>Описание:</b> {profile['short_desc']}\n\n"
        f"<b>Фокус анализа:</b>\n{focus_text}\n\n"
        f"<i>Выберите профиль для будущих исследований:</i>"
    )
    await message.reply(text, reply_markup=get_profiles_keyboard(current_profile_id), parse_mode="HTML")



@dp.message(Command("help"))
async def cmd_help(message: Message):
    if not is_authorized(message.from_user.id):
        return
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
    user_id = message.from_user.id
    if not is_authorized(user_id):
        return

    status_msg = await message.reply("⏳ Опрашиваю компоненты исследовательской лаборатории...", parse_mode="HTML")

    ollama_url = os.getenv("OLLAMA_BASE_URL", "http://192.168.1.20:11434")
    searxng_url = os.getenv("SEARX_URL", "http://searxng:8080")
    gptr_url = "http://researchlab-gpt-researcher:8000"
    retriever = os.getenv("RETRIEVER", "tavily").lower()
    tavily_key = os.getenv("TAVILY_API_KEY", "")

    ollama_status = "❌ Недоступен"
    models_status = []
    search_status = "❌ Недоступен"
    search_title = "Tavily API" if (retriever == "tavily" or tavily_key) else "SearXNG"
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
                    for target in ["deepseek-r1:14b", "qwen3.5:9b", "nomic-embed-text"]:
                        found = any(m.startswith(target) for m in model_names)
                        models_status.append(f"• <code>{target}</code>: {'✅ Готов' if found else '⚠️ Не найдена'}")
        except Exception as e:
            ollama_status = f"❌ Ошибка: {e}"

        # Check Search Engine (Tavily or SearXNG)
        if retriever == "tavily" or tavily_key:
            if not tavily_key:
                search_status = "⚠️ Ключ TAVILY_API_KEY не задан"
            else:
                try:
                    payload = json.dumps({"api_key": tavily_key, "query": "test", "max_results": 1})
                    headers = {"Content-Type": "application/json"}
                    async with session.post("https://api.tavily.com/search", data=payload, headers=headers) as resp:
                        if resp.status == 200:
                            search_status = "✅ Онлайн (Tavily Search API)"
                        else:
                            search_status = f"⚠️ HTTP {resp.status}"
                except Exception as e:
                    search_status = f"❌ {e}"
        else:
            try:
                async with session.get(f"{searxng_url}/search?q=test&format=json") as resp:
                    if resp.status == 200:
                        search_status = "✅ Онлайн (JSON поиск работает)"
                    else:
                        search_status = f"⚠️ HTTP {resp.status}"
            except Exception:
                try:
                    async with session.get(f"{searxng_url}/") as resp:
                        if resp.status == 200:
                            search_status = "✅ Онлайн"
                except Exception as e:
                    search_status = f"❌ {e}"

        # Check GPT-Researcher
        try:
            async with session.get(f"{gptr_url}/") as resp:
                if resp.status == 200:
                    gptr_status = "✅ Онлайн"
                else:
                    gptr_status = f"⚠️ HTTP {resp.status}"
        except Exception as e:
            gptr_status = f"❌ {e}"

    docs_count = len([f for f in os.listdir(MY_DOCS_DIR) if os.path.isfile(os.path.join(MY_DOCS_DIR, f))])
    outputs_count = len([f for f in os.listdir(OUTPUTS_DIR) if os.path.isfile(os.path.join(OUTPUTS_DIR, f))])

    models_block = "\n".join(models_status) if models_status else "• Модели не обнаружены"

    text = (
        f"🔬 <b>Статус Local Autonomous Research Lab:</b>\n\n"
        f"🧠 <b>GPU-сервер Ollama:</b> {ollama_status}\n"
        f"{models_block}\n\n"
        f"🔎 <b>Поисковый движок ({search_title}):</b> {search_status}\n"
        f"🌐 <b>GPT-Researcher Ядро:</b> {gptr_status}\n\n"
        f"📁 <b>Документов в my-docs/:</b> {docs_count}\n"
        f"📄 <b>Сохраненных отчетов в outputs/:</b> {outputs_count}"
    )

    await status_msg.edit_text(text, parse_mode="HTML")


@dp.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext):
    user_id = message.from_user.id
    if not is_authorized(user_id):
        return

    task = active_tasks.get(user_id)
    if task and not task.done():
        task.cancel()
        active_tasks.pop(user_id, None)
        await state.clear()
        await message.reply("🛑 Исследование успешно остановлено.")
    else:
        await state.clear()
        await message.reply("В данный момент активных исследований нет.")


@dp.message(F.document)
async def handle_document(message: Message, bot: Bot):
    user_id = message.from_user.id
    if not is_authorized(user_id):
        return

    doc = message.document
    filename = doc.file_name or f"doc_{int(time.time())}"
    dest_path = os.path.join(MY_DOCS_DIR, filename)

    status_msg = await message.reply(f"⏳ Скачиваю <code>{filename}</code> в базу знаний...", parse_mode="HTML")
    try:
        file = await bot.get_file(doc.file_id)
        await bot.download_file(file.file_path, dest_path)
        await status_msg.edit_text(
            f"✅ Файл <b>{filename}</b> сохранен в локальную базу знаний <code>my-docs/</code>!\n\n"
            f"Теперь вы можете отправить тему для исследования и выбрать источник <b>«My Docs (RAG) 📁»</b>.",
            parse_mode="HTML"
        )
    except Exception as e:
        logger.error(f"Failed to download doc: {e}")
        await status_msg.edit_text(f"❌ Ошибка при сохранении файла: {e}")


@dp.message(F.text & ~F.text.startswith("/"))
async def handle_query(message: Message, state: FSMContext):
    user_id = message.from_user.id
    if not is_authorized(user_id):
        await message.reply(
            f"⛔ Доступ ограничен.\nВаш Telegram ID: <code>{user_id}</code>\n"
            f"Добавьте его в <code>TELEGRAM_ALLOWED_USER_IDS</code> в .env",
            parse_mode="HTML"
        )
        return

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
        f"🎯 <b>Тема исследования:</b>\n<i>«{query}»</i>\n\n"
        f"Профиль: <b>{profile['title']}</b>\n"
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
            f"🎯 <b>Тема исследования:</b>\n<i>«{query}»</i>\n\n"
            f"Выбран профиль: <b>{profile['title']}</b>\n"
            f"Настройте параметры ниже и нажмите <b>«Начать исследование»</b>:"
        )
        await callback.message.edit_text(text, reply_markup=get_config_keyboard(user_id), parse_mode="HTML")
    else:
        text = (
            f"✅ Профиль по умолчанию изменен на: <b>{profile['title']}</b>\n\n"
            f"<i>{profile['short_desc']}</i>\n\n"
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
        f"🎯 <b>Тема исследования:</b>\n<i>«{query}»</i>\n\n"
        f"Профиль: <b>{profile['title']}</b>\n"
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
    cfg = user_configs.get(user_id)
    if not cfg or not cfg.get("query"):
        await callback.answer("Ошибка: тема не найдена. Отправьте тему заново.", show_alert=True)
        return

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
        f"📌 <b>Тема:</b> <i>«{query}»</i>\n"
        f"🎯 <b>Профиль:</b> {profile['title']}\n"
        f"📊 <b>Режим:</b> {type_label} | 🎭 <b>Тон:</b> {tone}\n\n"
        f"⏳ <i>Инициализация мультиагентного ядра...</i>",
        parse_mode="HTML"
    )
    await callback.answer()

    # Launch background task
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
    current_status = "Подключение к ядру исследования..."
    collected_report = ""
    file_paths: Dict[str, str] = {}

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
        async with websockets.connect(
            GPTR_WS_URL,
            max_size=50 * 1024 * 1024,
            ping_interval=None,
            close_timeout=120
        ) as ws:
            # Send start command
            await ws.send(f"start {json.dumps(start_payload)}")

            async for message in ws:
                now = time.time()
                try:
                    data = json.loads(message)
                except Exception:
                    continue

                msg_type = data.get("type")

                if msg_type == "logs":
                    output = data.get("output", "")
                    if output:
                        current_status = output
                        # Throttle message edits to prevent Telegram rate limit (429)
                        if now - last_edit_time > 3.0:
                            last_edit_time = now
                            try:
                                await bot.edit_message_text(
                                    chat_id=chat_id,
                                    message_id=status_msg_id,
                                    text=(
                                        f"🔬 <b>Идет исследование:</b>\n"
                                        f"<i>«{query}»</i>\n\n"
                                        f"🎯 <b>Профиль:</b> {profile['title']}\n"
                                        f"🔄 <b>Текущий шаг:</b>\n{current_status}"
                                    ),
                                    parse_mode="HTML"
                                )
                            except Exception:
                                pass

                elif msg_type == "report":
                    collected_report = data.get("output", "")

                elif msg_type == "path":
                    # Finished, file paths received
                    file_paths = data.get("output", {})
                    break

        # Research finished!
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=status_msg_id,
            text=(
                f"✅ <b>Исследование завершено!</b>\n"
                f"📌 <b>Тема:</b> <i>«{query}»</i>\n"
                f"🎯 <b>Профиль:</b> {profile['title']}\n\n"
                f"📄 Структурирую файлы и выгружаю отчет..."
            ),
            parse_mode="HTML"
        )


        # Organize generated files into outputs/YYYY-MM-DD/HH-MM_<Topic>/
        organized_files = {}
        try:
            organized_files = organize_research_task(query, file_paths, OUTPUTS_DIR)
        except Exception as e:
            logger.error(f"Error organizing research output: {e}")

        # Send report summary if available
        if collected_report:
            preview = collected_report[:3500]
            if len(collected_report) > 3500:
                preview += "\n\n<i>[Полный текст отчета прикреплен в файлах ниже...]</i>"
            try:
                await bot.send_message(
                    chat_id=chat_id,
                    text=f"📋 <b>Выжимка отчета:</b>\n\n{preview}",
                    parse_mode="Markdown"
                )
            except Exception:
                # If markdown parsing fails due to unescaped chars, send plain text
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

            if not file_to_send and file_paths.get(ext):
                candidate = os.path.join(OUTPUTS_DIR, os.path.basename(file_paths[ext]))
                if os.path.exists(candidate):
                    file_to_send = candidate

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
    except Exception as e:
        logger.error(f"Error during research ws: {e}\n{traceback.format_exc()}")
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=status_msg_id,
                text=f"❌ <b>Произошла ошибка при исследовании:</b>\n<code>{str(e)}</code>",
                parse_mode="HTML"
            )
        except Exception:
            pass
    finally:
        active_tasks.pop(user_id, None)
        await state.clear()


async def main():
    if not BOT_TOKEN:
        logger.error("Cannot start bot: TELEGRAM_BOT_TOKEN is missing!")
        while True:
            await asyncio.sleep(60)

    bot = Bot(token=BOT_TOKEN)
    logger.info("Starting Telegram Bot long-polling...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
