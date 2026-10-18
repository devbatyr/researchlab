import asyncio
import logging
import os
import time
from datetime import datetime, timezone
from typing import Optional

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramRetryAfter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message

from ...config import Settings
from ...domain.card import build_card, render_html, render_plain
from ...domain.consistency import message_lines
from ...domain.models import ProgressSnapshot, ResearchRequest, RunRecord, RunStatus, Stage, generate_run_id
from ...domain.profiles import get_profile
from ...domain.upload_wait import upload_wait
from ...services.delivery import (
    clip,
    escape_html,
    split_telegram_message,
    strip_yaml_frontmatter,
)
from ...services.runner import ResearchRunner
from ...services.store import StoreService
from ..keyboards import (
    REPEAT_COMPARE_PREFIX,
    REPEAT_UPLOAD_PREFIX,
    REPORT_TYPE_LABELS,
    UPLOAD_CANCEL,
    get_card_keyboard,
    get_config_keyboard,
    get_delivery_keyboard,
    get_profiles_keyboard,
)
from ..progress_view import format_progress_message
from ..states import ResearchFlow
from ..texts import PROFILES_MENU_TEXT
from .config import build_config_text

logger = logging.getLogger("researchlab-handlers-research")
router = Router()


@router.message(F.text & ~F.text.startswith("/"))
async def handle_query(
    message: Message,
    state: FSMContext,
    settings: Settings,
    runner: ResearchRunner,
    user_configs: dict,
    store: Optional[StoreService] = None,
):
    user_id = message.from_user.id

    if runner.is_running(user_id):
        await message.reply("⚠️ У вас уже запущено исследование! Дождитесь окончания или отмените его командой /cancel.")
        return

    query = message.text.strip()
    saved_prefs = None
    if store:
        try:
            saved_prefs = await store.get_user_prefs(user_id)
        except Exception as e:
            logger.warning("Failed to fetch user prefs from store, falling back to memory: %s", e)
    if saved_prefs:
        prev_profile = saved_prefs.profile
        prev_report_type = saved_prefs.report_type
        prev_source = saved_prefs.source
    else:
        prev_cfg = user_configs.get(user_id, {})
        prev_profile = prev_cfg.get("profile", settings.default_research_profile)
        prev_report_type = prev_cfg.get("report_type", "detailed_report")
        prev_source = prev_cfg.get("report_source", "web")

    profile = get_profile(prev_profile)
    prev_cfg = user_configs.get(user_id, {})
    if prev_cfg.get("tone_manually_set"):
        chosen_tone = prev_cfg.get("tone", profile.get("recommended_tone", "Analytical"))
        tone_manually_set = True
    else:
        chosen_tone = profile.get("recommended_tone", "Analytical")
        tone_manually_set = False

    user_configs[user_id] = {
        "query": query,
        "profile": prev_profile,
        "report_type": prev_report_type,
        "tone": chosen_tone,
        "tone_manually_set": tone_manually_set,
        "report_source": prev_source
    }

    await state.set_state(ResearchFlow.configuring)
    profile = get_profile(prev_profile, tone=chosen_tone)
    text, has_warn = await build_config_text(user_configs[user_id], profile, store)
    await message.reply(
        text,
        reply_markup=get_config_keyboard(user_configs[user_id], profile, has_warn),
        parse_mode="HTML"
    )


@router.callback_query(F.data == "start_research")
async def cb_start_research(
    callback: CallbackQuery,
    state: FSMContext,
    bot: Bot,
    settings: Settings,
    runner: ResearchRunner,
    user_configs: dict,
    store: Optional[StoreService] = None,
    status_new_message: bool = False,
):
    """The start of a run. `status_new_message` (MP-52 review): the start from a button under the report card - the status is a new message,
    the card (its text and its buttons) stays as it is. The configurator and the document start edit their own message as before."""
    user_id = callback.from_user.id

    # Atomic slot reservation before any await to prevent race condition on double tap (S1)
    if not runner.try_reserve(user_id):
        await callback.answer("⚠️ У вас уже запущено исследование! Дождитесь его окончания или отмените через /cancel.", show_alert=True)
        return

    # Immediately remove inline keyboard (not for a start from a card: its buttons stay)
    if not status_new_message:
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
        tone = cfg.get("tone", "Analytical")
        profile = get_profile(profile_id, tone=tone)
        report_type = cfg.get("report_type", "detailed_report")
        type_label = REPORT_TYPE_LABELS.get(report_type, report_type)
        report_source = cfg.get("report_source", "web")
        parent_run_id = cfg.pop("parent_run_id", None)  # MP-50: one-shot: the run that this one deepens
        repeat_of = cfg.pop("repeat_of", None)  # MP-43 / MP-52: one-shot: the run this one repeats (the consistency is compared)
        extra_document = cfg.pop("extra_document", None)  # MP-52: one-shot: the file the user sent for the repeat
        run_id = generate_run_id()

        status_text = (
            f"🚀 <b>Исследование запущено!</b>\n"
            f"📌 <b>Тема:</b> <i>«{escape_html(query)}»</i>\n"
            f"🎯 <b>Профиль:</b> {escape_html(profile['title'])}\n"
            f"📊 <b>Режим:</b> {type_label} | 🎭 <b>Тон:</b> {tone}\n\n"
            f"⏳ <i>Инициализация мультиагентного ядра...</i>"
        )
        if status_new_message:  # a start from a card: the status is a message of its own, the card stays
            status_msg = await callback.message.answer(status_text, parse_mode="HTML")
        else:
            status_msg = await callback.message.edit_text(status_text, parse_mode="HTML")
        await callback.answer()

        req = ResearchRequest(
            user_id=user_id,
            chat_id=callback.message.chat.id,
            status_msg_id=status_msg.message_id,
            query=query,
            profile_id=profile_id,
            report_type=report_type,
            tone=tone,
            report_source=report_source,
            run_id=run_id,
            parent_run_id=parent_run_id,
            repeat_of=repeat_of,
            extra_document=extra_document,
        )

        if store:
            now = datetime.now(timezone.utc)
            try:
                await store.create_run(
                    RunRecord(
                        run_id=run_id,
                        user_id=user_id,
                        chat_id=callback.message.chat.id,
                        status_msg_id=status_msg.message_id,
                        request={
                            "query": query,
                            "profile_id": profile_id,
                            "report_type": report_type,
                            "tone": tone,
                            "report_source": report_source,
                        },
                        status=RunStatus.RUNNING.value,
                        stage=Stage.PLANNING.value,
                        created_at=now,
                        started_at=now,
                    )
                )
                await store.save_user_prefs(
                    user_id=user_id,
                    profile=profile_id,
                    tone=tone,
                    report_type=report_type,
                    source=report_source,
                )
            except Exception as e:
                logger.error("Failed to record run or prefs to store: %s", e)

        task = asyncio.create_task(
            execute_research_flow(
                bot=bot,
                settings=settings,
                runner=runner,
                req=req,
                profile=profile,
                state=state,
                store=store,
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
    state: FSMContext,
    store: Optional[StoreService] = None,
) -> None:
    started_at = time.time()
    last_edit_time = 0.0
    last_status_text = ""
    last_stage: Optional[Stage] = None
    last_db_stage: Optional[Stage] = None
    last_snapshot = ProgressSnapshot(stage=Stage.IDLE)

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
        nonlocal last_edit_time, last_status_text, last_stage, last_db_stage, last_snapshot
        now = time.time()
        last_snapshot = snapshot
        elapsed_s = now - started_at
        new_text = format_progress_message(
            req.query,
            profile["title"],
            snapshot,
            elapsed_s=elapsed_s,
        )

        # Update run in database when stage changes
        if snapshot.stage != last_db_stage and store and req.run_id:
            try:
                await store.update_run(
                    req.run_id,
                    stage=snapshot.stage.value,
                    sources=list(snapshot.sources),
                )
                last_db_stage = snapshot.stage
            except Exception as e:
                logger.debug("Failed to update run progress in store: %s", e)

        # Bypass throttling on stage transitions for Telegram message (S2)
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

    # Background status ticker every 30s during silent phases (P29)
    ticker_stop_event = asyncio.Event()

    async def _status_ticker() -> None:
        nonlocal last_status_text, last_edit_time
        interval = max(5.0, settings.status_edit_min_interval_s)
        while not ticker_stop_event.is_set():
            try:
                await asyncio.wait_for(ticker_stop_event.wait(), timeout=interval)
                break
            except asyncio.TimeoutError:
                pass

            if ticker_stop_event.is_set():
                break

            now = time.time()
            if last_snapshot.stage in (Stage.PLANNING, Stage.COLLECTING, Stage.SYNTHESIS):

                elapsed_s = now - started_at
                new_text = format_progress_message(
                    req.query,
                    profile["title"],
                    last_snapshot,
                    elapsed_s=elapsed_s,
                )
                if new_text != last_status_text:
                    try:
                        await bot.edit_message_text(
                            chat_id=req.chat_id,
                            message_id=req.status_msg_id,
                            text=new_text,
                            parse_mode="HTML",
                        )
                        last_status_text = new_text
                        last_edit_time = now
                    except TelegramRetryAfter as e:
                        logger.warning(f"Ticker Telegram retry-after: wait {e.retry_after}s")
                    except Exception as e:
                        logger.debug(f"Ticker status edit failed: {e}")

    ticker_task = asyncio.create_task(_status_ticker())

    try:
        try:
            result = await runner.run_task(
                req=req,
                on_progress=on_progress,
                on_queue_update=on_queue_update
            )
        finally:
            ticker_stop_event.set()
            ticker_task.cancel()
            try:
                await ticker_task
            except asyncio.CancelledError:
                pass

        if result.status == RunStatus.CANCELLED:
            if runner.is_shutting_down:
                if store and req.run_id:
                    try:
                        await store.update_run(
                            req.run_id,
                            status="interrupted",
                            stage=Stage.CANCELLED.value,
                            finished_at=datetime.now(timezone.utc),
                            error="⚠️ Бот перезапускался, прогон прерван",
                            sources=list(last_snapshot.sources),
                        )
                    except Exception as e:
                        logger.warning("Could not update cancelled run in store: %s", e)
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
                if store and req.run_id:
                    try:
                        await store.update_run(
                            req.run_id,
                            status=RunStatus.CANCELLED.value,
                            stage=Stage.CANCELLED.value,
                            finished_at=datetime.now(timezone.utc),
                            error="Исследование остановлено",
                            sources=list(last_snapshot.sources),
                        )
                    except Exception as e:
                        logger.warning("Could not update cancelled run in store: %s", e)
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
            if store and req.run_id:
                try:
                    await store.update_run(
                        req.run_id,
                        status=RunStatus.FAILED.value,
                        stage=Stage.FAILED.value,
                        finished_at=datetime.now(timezone.utc),
                        error=result.error_message,
                        sources=list(last_snapshot.sources),
                        artifacts=result.organized_files,
                        quality=result.quality or None,  # B9-1: core_error / search_cache_miss for a run the core failed
                    )
                except Exception as e:
                    logger.warning("Could not update failed run in store: %s", e)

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
        report_len = result.report_chars if result.report_chars > 0 else len(strip_yaml_frontmatter(result.report_content).strip())

        if store and req.run_id:
            try:
                await store.update_run(
                    req.run_id,
                    status=result.status.value,
                    stage=Stage.COMPLETED.value,
                    finished_at=datetime.now(timezone.utc),
                    report_chars=report_len,
                    sources=list(last_snapshot.sources),
                    artifacts=result.organized_files,
                    quality=result.quality or {"passed": True, "grounding": result.grounding},
                )
            except Exception as e:
                logger.warning("Could not update completed run in store: %s", e)

        status_title = "✅ <b>Исследование завершено!</b>"
        truncation_line = ""
        if result.status == RunStatus.DEGRADED:
            status_title = "⚠️ <b>Исследование завершено с предупреждением (отчёт обрезан):</b>"
            truncation_line = "⚠️ <b>Внимание:</b> Генерация отчёта была оборвана досрочно (отсутствует заключение).\n"

        grounding_line = ""
        if result.grounding:
            ungrounded_cnt = result.grounding.get("ungrounded_count", 0)
            rate = result.grounding.get("rate")
            if ungrounded_cnt > 0:
                grounding_line = f"⚠️ <b>Проверка фактов:</b> {ungrounded_cnt} неподтверждённых значений (помечены в файле отчёта)\n"
            elif rate is not None:
                grounding_line = "🛡️ <b>Проверка фактов:</b> все регистры и числа подтверждены источниками (100%)\n"

        try:
            await bot.edit_message_text(
                chat_id=req.chat_id,
                message_id=req.status_msg_id,
                text=(
                    f"{status_title}\n"
                    f"📌 <b>Тема:</b> <i>«{escape_html(req.query)}»</i>\n"
                    f"🎯 <b>Профиль:</b> {escape_html(profile['title'])}\n"
                    f"{truncation_line}"
                    f"{grounding_line}\n"
                    f"📄 Отчёт сформирован и проверен ({report_len} симв.). Отправляю выжимку и файл..."
                ),
                parse_mode="HTML"
            )
        except Exception as e:
            logger.warning(f"Could not edit completion message: {e}")


        # MP-51: the report card (one message) instead of the paragraph of the Conclusion; HTML, plain text if Telegram refuses it
        card = build_card(result.report_content)
        deepen_aspects = (result.quality or {}).get("deepen") if isinstance(result.quality, dict) else None
        deepen_kb = get_card_keyboard(req.run_id or "", list(deepen_aspects or [])) if req.run_id else None  # MP-50, MP-52
        try:
            await bot.send_message(chat_id=req.chat_id, text=render_html(card), parse_mode="HTML", reply_markup=deepen_kb)
        except Exception as e:
            logger.warning("Could not send the report card in HTML: %s. Falling back to plain text", e)
            await bot.send_message(chat_id=req.chat_id, text=render_plain(card), parse_mode=None, reply_markup=deepen_kb)
        # MP-43: the second run of the same topic: the discrepancies of the fact sheets (at most 10 lines, plain text)
        consistency = (result.quality or {}).get("consistency") if isinstance(result.quality, dict) else None
        if consistency and not consistency.get("error"):
            try:
                await bot.send_message(chat_id=req.chat_id, text="\n".join(message_lines(consistency)), parse_mode=None)
            except Exception as e:
                logger.warning("Could not send the consistency message: %s", e)


        # Send Markdown report file with delivery keyboard
        delivery_kb = get_delivery_keyboard(req.run_id) if req.run_id else None
        md_file = result.organized_files.get("md") if result.organized_files else None
        if md_file and os.path.exists(md_file):
            try:
                doc = FSInputFile(md_file)
                await bot.send_document(
                    chat_id=req.chat_id,
                    document=doc,
                    caption=f"📎 Отчёт: {os.path.basename(md_file)}",
                    reply_markup=delivery_kb,
                )
            except Exception as e:
                logger.error(f"Error sending md file: {e}")
                await bot.send_message(
                    chat_id=req.chat_id,
                    text="⚠️ Файл отчета сгенерирован на сервере, но не удалось отправить его в Telegram. Проверьте папку outputs/.",
                    reply_markup=delivery_kb,
                )
        else:
            await bot.send_message(
                chat_id=req.chat_id,
                text="⚠️ Файл отчета сгенерирован на сервере, но не удалось отправить его в Telegram. Проверьте папку outputs/.",
                reply_markup=delivery_kb,
            )

    finally:
        runner.remove_task(req.user_id)
        await state.clear()


@router.callback_query(F.data.startswith("dp:"))
async def cb_deepen(
    callback: CallbackQuery,
    state: FSMContext,
    bot: Bot,
    settings: Settings,
    runner: ResearchRunner,
    user_configs: dict,
    store: Optional[StoreService] = None,
):
    """MP-50: «🔎 Углубить» - a child run on one aspect of the parent: the parent's settings, research report, the snapshot as the document."""
    from ...domain.deepen import child_query, parse_deepen_callback

    parsed = parse_deepen_callback(callback.data)
    if parsed is None or store is None:
        await callback.answer("Не удалось открыть углубление.", show_alert=True)
        return
    run_id, index = parsed
    parent = await store.get_run(run_id)
    aspects = list((parent.quality or {}).get("deepen") or []) if parent and isinstance(parent.quality, dict) else []
    if not parent or not parent.request or index >= len(aspects):
        await callback.answer("Прогон или аспект не найден.", show_alert=True)
        return
    req = parent.request
    user_id = callback.from_user.id
    user_configs[user_id] = {
        "query": child_query(req.get("query", ""), aspects[index]),
        "profile": req.get("profile_id", settings.default_research_profile),
        "tone": req.get("tone", "Analytical"),
        "tone_manually_set": True,
        "report_type": "research_report",
        "report_source": "hybrid",
        "parent_run_id": run_id,
    }
    await cb_start_research(
        callback=callback, state=state, bot=bot, settings=settings, runner=runner, user_configs=user_configs, store=store,
        status_new_message=True,
    )


@router.callback_query(F.data.startswith("repeat_critical_"))
async def cb_repeat_critical(
    callback: CallbackQuery,
    state: FSMContext,
    settings: Settings,
    user_configs: dict,
    store: Optional[StoreService] = None,
):
    run_id = callback.data.replace("repeat_critical_", "")
    user_id = callback.from_user.id
    query = ""
    profile_id = settings.default_research_profile
    mode = "detailed_report"
    source = "web"

    if store:
        try:
            run = await store.get_run(run_id)
            if run and run.request:
                query = run.request.get("query", "")
                profile_id = run.request.get("profile_id", profile_id)
                mode = run.request.get("report_type", mode)
                source = run.request.get("report_source", source)
        except Exception as e:
            logger.debug("Failed to get run %s from store: %s", run_id, e)

    if not query:
        cfg = user_configs.get(user_id, {})
        query = cfg.get("query", "")

    if not query:
        await callback.answer("Тема не найдена в истории", show_alert=True)
        return

    profile = get_profile(profile_id, tone="Critical")
    user_configs[user_id] = {
        "query": query,
        "profile": profile_id,
        "report_type": mode,
        "tone": "Critical",
        "tone_manually_set": True,
        "report_source": source,
    }
    await state.set_state(ResearchFlow.configuring)
    text, has_warn = await build_config_text(user_configs[user_id], profile, store)
    await callback.message.reply(
        text,
        reply_markup=get_config_keyboard(user_configs[user_id], profile, has_warn),
        parse_mode="HTML",
    )
    await callback.answer("Выбран тон Critical")


@router.callback_query(F.data.startswith("repeat_profile_"))
async def cb_repeat_profile(
    callback: CallbackQuery,
    state: FSMContext,
    settings: Settings,
    user_configs: dict,
    store: Optional[StoreService] = None,
):
    run_id = callback.data.replace("repeat_profile_", "")
    user_id = callback.from_user.id
    query = ""
    profile_id = settings.default_research_profile

    if store:
        try:
            run = await store.get_run(run_id)
            if run and run.request:
                query = run.request.get("query", "")
                profile_id = run.request.get("profile_id", profile_id)
        except Exception as e:
            logger.debug("Failed to get run %s from store: %s", run_id, e)

    if not query:
        cfg = user_configs.get(user_id, {})
        query = cfg.get("query", "")

    if not query:
        await callback.answer("Тема не найдена в истории", show_alert=True)
        return

    cfg = user_configs.setdefault(user_id, {})
    cfg["query"] = query
    await state.set_state(ResearchFlow.configuring)
    await callback.message.reply(
        PROFILES_MENU_TEXT,
        reply_markup=get_profiles_keyboard(profile_id),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("show_sources_"))
async def cb_show_sources(
    callback: CallbackQuery,
    store: Optional[StoreService] = None,
):
    run_id = callback.data.replace("show_sources_", "")
    sources = []
    if store:
        try:
            run = await store.get_run(run_id)
            if run and run.sources:
                sources = run.sources
        except Exception as e:
            logger.debug("Failed to get sources for run %s from store: %s", run_id, e)

    if not sources:
        await callback.answer("Источники не найдены для этого исследования.", show_alert=True)
        return

    lines = [f"📂 <b>Источники исследования ({len(sources)}):</b>\n"]
    for idx, s in enumerate(sources, 1):
        s_esc = escape_html(s)
        lines.append(f"{idx}. <a href=\"{s_esc}\">{s_esc}</a>")

    full_text = "\n".join(lines)
    chunks = split_telegram_message(full_text, max_len=4000)
    for c in chunks:
        await callback.message.reply(c, parse_mode="HTML", disable_web_page_preview=True)
    await callback.answer()


# ---- MP-52: the buttons under the card -----------------------------------------------------------------------------------------------------------------

class _StatusCallback:
    """What cb_start_research needs of a callback, for a start that comes from a document: the status message is the bot's own, and an
    alert becomes a message."""

    def __init__(self, user, message) -> None:
        self.from_user = user
        self.message = message

    async def answer(self, text: str = "", show_alert: bool = False, **_: object) -> None:
        if text:
            await self.message.answer(text)


def _parent_defaults(settings: Settings, req: dict) -> dict:
    return {
        "query": req.get("query", ""),
        "profile": req.get("profile_id", settings.default_research_profile),
        "tone": req.get("tone", "Analytical"),
        "tone_manually_set": True,
        "report_type": req.get("report_type", "research_report"),
        "report_source": req.get("report_source", "web"),
    }


@router.callback_query(F.data.startswith(REPEAT_COMPARE_PREFIX))
async def cb_repeat_compare(
    callback: CallbackQuery,
    state: FSMContext,
    bot: Bot,
    settings: Settings,
    runner: ResearchRunner,
    user_configs: dict,
    store: Optional[StoreService] = None,
):
    """MP-52: «🔁 Повторить и сравнить» - the same topic and settings, repeat_of = this run (MP-43); the consistency comes after the card."""
    run_id = (callback.data or "")[len(REPEAT_COMPARE_PREFIX):]
    parent = await store.get_run(run_id) if store else None
    if not parent or not parent.request:
        await callback.answer("Прогон не найден в истории.", show_alert=True)
        return
    user_configs[callback.from_user.id] = {**_parent_defaults(settings, parent.request), "repeat_of": run_id}
    await cb_start_research(
        callback=callback, state=state, bot=bot, settings=settings, runner=runner, user_configs=user_configs, store=store,
        status_new_message=True,
    )


@router.callback_query(F.data.startswith(REPEAT_UPLOAD_PREFIX))
async def cb_repeat_upload(callback: CallbackQuery, store: Optional[StoreService] = None, settings: Optional[Settings] = None):
    """MP-52: «📎 Добавить документ и повторить» - the bot waits for a PDF, MD or TXT for 10 minutes; the repeat starts with the file."""
    run_id = (callback.data or "")[len(REPEAT_UPLOAD_PREFIX):]
    parent = await store.get_run(run_id) if store else None
    if not parent or not parent.request:
        await callback.answer("Прогон не найден в истории.", show_alert=True)
        return
    prompt = await callback.message.answer(
        "📎 Пришлите файл <b>PDF, MD или TXT</b> — повтор темы пойдёт с ним и с вашими документами (источник «Документы и интернет»).\n"
        "Ожидание 10 минут. Отмена — кнопкой или командой /cancel.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data=UPLOAD_CANCEL)]]),
    )
    upload_wait.arm(callback.from_user.id, run_id, chat_id=prompt.chat.id, prompt_message_id=prompt.message_id)
    await callback.answer()


@router.callback_query(F.data == UPLOAD_CANCEL)
async def cb_upload_cancel(callback: CallbackQuery):
    dropped = upload_wait.cancel(callback.from_user.id)
    await callback.answer("Ожидание файла отменено." if dropped else "Ожидания файла нет.")
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception as e:
        logger.debug(f"Could not clear the upload prompt: {e}")


async def start_from_upload(
    message,
    bot: Bot,
    settings: Settings,
    runner: ResearchRunner,
    user_configs: dict,
    store: Optional[StoreService],
    state: FSMContext,
    pending,
    rel_path: str,
) -> None:
    """MP-52: the file came: the repeat of the waiting run starts with it (the same start as the button of the card: one slot, one queue)."""
    parent = await store.get_run(pending.run_id) if store else None
    if not parent or not parent.request:
        await message.answer("Прогон, который нужно повторить, не найден в истории.")
        return
    status = await message.answer("📎 Файл получен, запускаю повтор.")
    user_configs[message.from_user.id] = {
        **_parent_defaults(settings, parent.request),
        "report_source": "hybrid",
        "repeat_of": pending.run_id,
        "extra_document": rel_path,
    }
    await cb_start_research(
        callback=_StatusCallback(message.from_user, status), state=state, bot=bot, settings=settings, runner=runner,
        user_configs=user_configs, store=store,
    )
