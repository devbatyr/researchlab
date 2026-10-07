import asyncio
import logging
import os
import time
from typing import Optional

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramRetryAfter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, FSInputFile, Message

from ...config import Settings
from ...domain.models import ProgressSnapshot, ResearchRequest, RunStatus, Stage
from ...domain.profiles import get_profile
from ...services.delivery import clip, escape_html, prepare_preview
from ...services.runner import ResearchRunner
from ..keyboards import REPORT_TYPE_LABELS, get_config_keyboard
from ..progress_view import format_progress_message
from ..states import ResearchFlow

logger = logging.getLogger("researchlab-handlers-research")
router = Router()


@router.message(F.text & ~F.text.startswith("/"))
async def handle_query(message: Message, state: FSMContext, settings: Settings, runner: ResearchRunner, user_configs: dict):
    user_id = message.from_user.id

    if runner.is_running(user_id):
        await message.reply("⚠️ У вас уже запущено исследование! Дождитесь окончания или отмените его командой /cancel.")
        return

    query = message.text.strip()
    prev_cfg = user_configs.get(user_id, {})
    prev_profile = prev_cfg.get("profile", settings.default_research_profile)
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
        f"🎯 <b>Тема исследования:</b>\n<i>«{escape_html(query)}»</i>\n\n"
        f"Профиль: <b>{escape_html(profile['title'])}</b>\n"
        f"Настройте параметры ниже и нажмите <b>«Начать исследование»</b>:",
        reply_markup=get_config_keyboard(user_configs[user_id]),
        parse_mode="HTML"
    )


@router.callback_query(F.data == "start_research")
async def cb_start_research(
    callback: CallbackQuery,
    state: FSMContext,
    bot: Bot,
    settings: Settings,
    runner: ResearchRunner,
    user_configs: dict
):
    user_id = callback.from_user.id

    # Atomic slot reservation before any await to prevent race condition on double tap (S1)
    if not runner.try_reserve(user_id):
        await callback.answer("⚠️ У вас уже запущено исследование! Дождитесь его окончания или отмените через /cancel.", show_alert=True)
        return

    # Immediately remove inline keyboard
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception as e:
        logger.debug(f"Could not clear reply markup: {e}")

    cfg = user_configs.get(user_id)
    if not cfg or not cfg.get("query"):
        runner.remove_task(user_id)
        await callback.answer("Ошибка: тема не найдена. Отправьте тему заново.", show_alert=True)
        return

    try:
        await state.set_state(ResearchFlow.running)
        query = cfg["query"]
        profile_id = cfg.get("profile", settings.default_research_profile)
        profile = get_profile(profile_id)
        report_type = cfg.get("report_type", "detailed_report")
        type_label = REPORT_TYPE_LABELS.get(report_type, report_type)
        tone = cfg.get("tone", "Analytical")
        report_source = cfg.get("report_source", "web")

        status_msg = await callback.message.edit_text(
            f"🚀 <b>Исследование запущено!</b>\n"
            f"📌 <b>Тема:</b> <i>«{escape_html(query)}»</i>\n"
            f"🎯 <b>Профиль:</b> {escape_html(profile['title'])}\n"
            f"📊 <b>Режим:</b> {type_label} | 🎭 <b>Тон:</b> {tone}\n\n"
            f"⏳ <i>Инициализация мультиагентного ядра...</i>",
            parse_mode="HTML"
        )
        await callback.answer()

        req = ResearchRequest(
            user_id=user_id,
            chat_id=callback.message.chat.id,
            status_msg_id=status_msg.message_id,
            query=query,
            profile_id=profile_id,
            report_type=report_type,
            tone=tone,
            report_source=report_source
        )

        task = asyncio.create_task(
            execute_research_flow(
                bot=bot,
                settings=settings,
                runner=runner,
                req=req,
                profile=profile,
                state=state
            )
        )
        runner.set_task(user_id, task)

    except Exception:
        runner.remove_task(user_id)
        raise


async def execute_research_flow(
    bot: Bot,
    settings: Settings,
    runner: ResearchRunner,
    req: ResearchRequest,
    profile: dict,
    state: FSMContext
) -> None:
    last_edit_time = 0.0
    last_status_text = ""
    last_stage: Optional[Stage] = None

    async def on_queue_update(queue_pos: int) -> None:
        try:
            await bot.edit_message_text(
                chat_id=req.chat_id,
                message_id=req.status_msg_id,
                text=(
                    f"⏳ <b>В очереди</b> (перед вами: {queue_pos - 1})\n"
                    f"📌 <b>Тема:</b> <i>«{escape_html(req.query)}»</i>\n\n"
                    f"Ожидание освобождения ресурсов GPU..."
                ),
                parse_mode="HTML"
            )
        except Exception as e:
            logger.debug(f"Failed to edit queue status: {e}")

    async def on_progress(snapshot: ProgressSnapshot) -> None:
        nonlocal last_edit_time, last_status_text, last_stage
        now = time.time()
        new_text = format_progress_message(req.query, profile["title"], snapshot)

        # Bypass throttling on stage transitions (S2)
        stage_changed = (last_stage is None or snapshot.stage != last_stage)
        time_elapsed = (now - last_edit_time >= settings.status_edit_min_interval_s)

        if new_text != last_status_text and (stage_changed or time_elapsed):
            try:
                await bot.edit_message_text(
                    chat_id=req.chat_id,
                    message_id=req.status_msg_id,
                    text=new_text,
                    parse_mode="HTML"
                )
                last_status_text = new_text
                last_edit_time = now
                last_stage = snapshot.stage
            except TelegramRetryAfter as e:
                logger.warning(f"Telegram retry-after: wait {e.retry_after}s")
                await asyncio.sleep(e.retry_after)
            except Exception as e:
                logger.debug(f"Status edit failed: {e}")

    try:
        result = await runner.run_task(
            req=req,
            on_progress=on_progress,
            on_queue_update=on_queue_update
        )

        if result.status == RunStatus.CANCELLED:
            if runner.is_shutting_down:
                try:
                    await bot.edit_message_text(
                        chat_id=req.chat_id,
                        message_id=req.status_msg_id,
                        text=f"⚠️ <b>Бот перезапускается, прогон прерван.</b>\n📌 <b>Тема:</b> <i>«{escape_html(req.query)}»</i>",
                        parse_mode="HTML"
                    )
                except Exception as e:
                    logger.debug(f"Failed to edit shutdown status: {e}")
            else:
                try:
                    await bot.edit_message_text(
                        chat_id=req.chat_id,
                        message_id=req.status_msg_id,
                        text=f"🛑 <b>Исследование остановлено</b>\n📌 <b>Тема:</b> <i>«{escape_html(req.query)}»</i>",
                        parse_mode="HTML"
                    )
                except Exception:
                    pass
            return

        if not result.success:
            err_title = escape_html(result.error_type or "Ошибка")
            err_body = escape_html(clip(result.error_message or "Неизвестная ошибка", 500))
            try:
                await bot.edit_message_text(
                    chat_id=req.chat_id,
                    message_id=req.status_msg_id,
                    text=f"❌ <b>Произошла ошибка ({err_title}):</b>\n<code>{err_body}</code>",
                    parse_mode="HTML"
                )
            except Exception:
                pass
            return

        # Success!
        report_len = len(result.report_content.strip())
        try:
            await bot.edit_message_text(
                chat_id=req.chat_id,
                message_id=req.status_msg_id,
                text=(
                    f"✅ <b>Исследование завершено!</b>\n"
                    f"📌 <b>Тема:</b> <i>«{escape_html(req.query)}»</i>\n"
                    f"🎯 <b>Профиль:</b> {escape_html(profile['title'])}\n\n"
                    f"📄 Отчёт сформирован и проверен ({report_len} симв.). Отправляю файлы..."
                ),
                parse_mode="HTML"
            )
        except Exception as e:
            logger.warning(f"Could not edit completion message: {e}")

        # Send preview text
        preview = prepare_preview(result.report_content, max_chars=settings.preview_max_chars)
        try:
            await bot.send_message(
                chat_id=req.chat_id,
                text=f"📋 Выжимка отчета:\n\n{preview}"
            )
        except Exception as e:
            logger.warning(f"Could not send preview text: {e}")

        # Send files
        sent_any = False
        for ext in ["pdf", "docx", "md"]:
            file_to_send = result.organized_files.get(ext)
            if file_to_send and os.path.exists(file_to_send):
                try:
                    doc = FSInputFile(file_to_send)
                    await bot.send_document(
                        chat_id=req.chat_id,
                        document=doc,
                        caption=f"📎 Отчет ({ext.upper()}): {os.path.basename(file_to_send)}"
                    )
                    sent_any = True
                except Exception as e:
                    logger.error(f"Error sending {ext} file: {e}")

        if not sent_any:
            await bot.send_message(
                chat_id=req.chat_id,
                text="⚠️ Файлы отчета сгенерированы на сервере, но не удалось отправить их в Telegram. Проверьте папку outputs/."
            )

    finally:
        runner.remove_task(req.user_id)
        await state.clear()
