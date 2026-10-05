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

# Keyboard generator
def get_config_keyboard(user_id: int) -> InlineKeyboardMarkup:
    cfg = user_configs.get(user_id, {
        "report_type": "research_report",
        "tone": "Analytical",
        "report_source": "web"
    })

    type_labels = {
        "summary": "Summary ⚡ (~2м)",
        "research_report": "Detailed 📚 (~8м)",
        "outline_report": "Outline 📝"
    }
    tone_labels = {
        "Analytical": "Analytical 🔬",
        "Objective": "Objective ⚖️",
        "Critical": "Critical 🛡",
        "Explanatory": "Explanatory 💡"
    }
    source_labels = {
        "web": "The Web 🌍",
        "my_docs": "My Docs (RAG) 📁"
    }

    current_type = cfg.get("report_type", "research_report")
    current_tone = cfg.get("tone", "Analytical")
    current_source = cfg.get("report_source", "web")

    kb = [
        [
            InlineKeyboardButton(
                text=f"📊 Тип: {type_labels.get(current_type, current_type)}",
                callback_data="cycle_type"
            )
        ],
        [
            InlineKeyboardButton(
                text=f"🎭 Тон: {tone_labels.get(current_tone, current_tone)}",
                callback_data="cycle_tone"
            )
        ],
        [
            InlineKeyboardButton(
                text=f"🌐 Источник: {source_labels.get(current_source, current_source)}",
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
        "Я автономный научный ассистент на базе <b>DeepSeek-R1 (14B)</b>, <b>Qwen 2.5/3.5</b> и <b>SearXNG</b>.\n\n"
        "<b>Как запустить исследование:</b>\n"
        "1. Просто отправьте мне тему или вопрос сообщением.\n"
        "2. Выберите параметры (тип отчета, тон, источник).\n"
        "3. Нажмите <b>«Начать исследование»</b>.\n\n"
        "<b>Локальный RAG:</b>\n"
        "• Отправьте мне PDF/DOCX файл — я сохраню его в <code>my-docs/</code> для анализа!\n\n"
        "<b>Команды:</b>\n"
        "/status — проверка связи с Ollama, SearXNG и GPU\n"
        "/cancel — остановить запущенное исследование\n"
        "/help — помощь",
        parse_mode="HTML"
    )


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
    user_configs[user_id] = {
        "query": query,
        "report_type": "research_report",
        "tone": "Analytical",
        "report_source": "web"
    }

    await state.set_state(ResearchFlow.configuring)
    await message.reply(
        f"🎯 <b>Тема исследования:</b>\n<i>«{query}»</i>\n\n"
        f"Настройте параметры ниже и нажмите <b>«Начать исследование»</b>:",
        reply_markup=get_config_keyboard(user_id),
        parse_mode="HTML"
    )


@dp.callback_query(F.data == "cycle_type")
async def cb_cycle_type(callback: CallbackQuery):
    user_id = callback.from_user.id
    cfg = user_configs.setdefault(user_id, {})
    types_cycle = ["research_report", "summary", "outline_report"]
    cur = cfg.get("report_type", "research_report")
    idx = (types_cycle.index(cur) + 1) % len(types_cycle) if cur in types_cycle else 0
    cfg["report_type"] = types_cycle[idx]
    await callback.message.edit_reply_markup(reply_markup=get_config_keyboard(user_id))
    await callback.answer()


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
    report_type = cfg.get("report_type", "research_report")
    tone = cfg.get("tone", "Analytical")
    report_source = cfg.get("report_source", "web")

    status_msg = await callback.message.edit_text(
        f"🚀 <b>Исследование запущено!</b>\n"
        f"📌 <b>Тема:</b> <i>«{query}»</i>\n"
        f"📊 <b>Режим:</b> {report_type} | 🎭 <b>Тон:</b> {tone}\n\n"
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
    report_type: str,
    tone: str,
    report_source: str,
    state: FSMContext
):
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
        "query_domains": []
    }

    try:
        async with websockets.connect(GPTR_WS_URL, max_size=20 * 1024 * 1024, ping_interval=20) as ws:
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
                f"📌 <b>Тема:</b> <i>«{query}»</i>\n\n"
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
