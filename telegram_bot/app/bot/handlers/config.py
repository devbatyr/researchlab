import logging
from typing import Any, Dict, Optional, Tuple

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from ...config import Settings
from ...domain.heuristics import check_multi_topic, check_system_design, check_visual_request
from ...domain.profiles import VALID_TONES, get_profile
from ...services.delivery import escape_html
from ...services.store import StoreService
from ..keyboards import (
    REPORT_TYPE_LABELS,
    get_config_keyboard,
    get_profiles_keyboard,
)
from ..progress_view import format_duration
from ..texts import PROFILES_MENU_TEXT

logger = logging.getLogger("researchlab-handlers-config")
router = Router()


async def build_config_text(
    cfg: Dict[str, Any],
    profile: Dict[str, Any],
    store: Optional[StoreService] = None,
) -> Tuple[str, bool]:
    """Build formatted configurator message with topic, warnings, estimates, and tone hints."""
    query = cfg.get("query", "")
    cur_mode = cfg.get("report_type", "detailed_report")
    cur_tone = cfg.get("tone", profile.get("recommended_tone", "Analytical"))

    # Warnings
    warnings = []
    sd_warn = check_system_design(query)
    if sd_warn:
        warnings.append(sd_warn)
    mt_warn = check_multi_topic(query)
    if mt_warn:
        warnings.append(mt_warn)
    if any("\u0400" <= c <= "\u04ff" for c in query):
        warnings.append("⚠️ <b>Язык темы:</b> рекомендуется писать тему исследования на английском языке для максимальной точности отчёта.")
    has_warning = len(warnings) > 0

    # Estimated duration from store medians
    est_str = ""
    if store:
        try:
            medians = await store.get_duration_medians()
            if cur_mode in medians:
                est_str = f"~{format_duration(medians[cur_mode])}"
        except Exception as e:
            logger.debug("Failed to get duration medians: %s", e)

    if not est_str:
        if cur_mode == "detailed_report":
            est_str = "~2 ч"
        elif cur_mode == "research_report":
            est_str = "~3-5 мин"
        elif cur_mode == "outline_report":
            est_str = "~2 мин"
        else:
            est_str = "~5 мин"

    # Tone hints
    tone_info = profile.get("tone_info", {})
    tone_hint = tone_info.get("hint", "")
    tone_when = tone_info.get("when", "")

    warn_block = ("\n\n" + "\n\n".join(warnings)) if warnings else ""
    visual = check_visual_request(query)  # MP-53: a note under the topic; the run is not blocked and the warning button is not shown
    if visual:
        warn_block += "\n\n" + escape_html(visual)

    text = (
        f"🎯 <b>Тема исследования:</b>\n<i>«{escape_html(query)}»</i>"
        f"{warn_block}\n\n"
        f"🏛 <b>Профиль:</b> {escape_html(profile['title'])}\n"
        f"⏱ <b>Оценка времени:</b> {est_str}\n\n"
        f"🎭 <b>Подсказка тона ({escape_html(cur_tone)}):</b>\n"
        f"<i>{escape_html(tone_hint)}</i>\n"
        f"💡 <i>Когда применять:</i> {escape_html(tone_when)}\n\n"
        f"Настройте параметры кнопками ниже и нажмите <b>«🚀 Начать исследование»</b>:"
    )
    return text, has_warning


async def _persist_prefs(store: Optional[StoreService], user_id: int, cfg: dict, default_profile: str) -> None:
    if store:
        try:
            await store.save_user_prefs(
                user_id=user_id,
                profile=cfg.get("profile", default_profile),
                tone=cfg.get("tone", "Analytical"),
                report_type=cfg.get("report_type", "detailed_report"),
                source=cfg.get("report_source", "web"),
            )
        except Exception as e:
            logger.debug("Failed to persist user prefs in store: %s", e)


@router.callback_query(F.data == "menu_profiles")
async def cb_menu_profiles(callback: CallbackQuery, settings: Settings, user_configs: dict):
    user_id = callback.from_user.id
    cfg = user_configs.setdefault(user_id, {})
    current_profile_id = cfg.get("profile", settings.default_research_profile)

    await callback.message.edit_text(
        PROFILES_MENU_TEXT,
        reply_markup=get_profiles_keyboard(current_profile_id),
        parse_mode="HTML"
    )
    await callback.answer()


@router.callback_query(F.data.startswith("set_profile_"))
async def cb_set_profile(
    callback: CallbackQuery,
    settings: Settings,
    user_configs: dict,
    store: Optional[StoreService] = None,
):
    user_id = callback.from_user.id
    profile_id = callback.data.replace("set_profile_", "")
    cfg = user_configs.setdefault(user_id, {})
    cfg["profile"] = profile_id
    profile = get_profile(profile_id)
    cfg["tone"] = profile.get("recommended_tone", "Analytical")
    cfg["tone_manually_set"] = False
    query = cfg.get("query", "")

    await _persist_prefs(store, user_id, cfg, settings.default_research_profile)

    if query:
        text, has_warn = await build_config_text(cfg, profile, store)
        await callback.message.edit_text(
            text,
            reply_markup=get_config_keyboard(cfg, profile, has_warn),
            parse_mode="HTML",
        )
    else:
        text = (
            f"✅ Профиль по умолчанию изменен на: <b>{escape_html(profile['title'])}</b>\n\n"
            f"<i>{escape_html(profile['short_desc'])}</i>\n\n"
            "Отправьте мне любую тему для запуска исследования."
        )
        await callback.message.edit_text(text, parse_mode="HTML")
    await callback.answer(f"Выбран профиль: {profile['title']}")


@router.callback_query(F.data == "back_to_config")
async def cb_back_to_config(
    callback: CallbackQuery,
    settings: Settings,
    user_configs: dict,
    store: Optional[StoreService] = None,
):
    user_id = callback.from_user.id
    cfg = user_configs.setdefault(user_id, {})
    profile = get_profile(
        cfg.get("profile", settings.default_research_profile),
        tone=cfg.get("tone"),
    )
    text, has_warn = await build_config_text(cfg, profile, store)
    await callback.message.edit_text(
        text,
        reply_markup=get_config_keyboard(cfg, profile, has_warn),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("set_mode_"))
async def cb_set_mode(
    callback: CallbackQuery,
    settings: Settings,
    user_configs: dict,
    store: Optional[StoreService] = None,
):
    user_id = callback.from_user.id
    new_mode = callback.data.replace("set_mode_", "")
    cfg = user_configs.setdefault(user_id, {})
    cfg["report_type"] = new_mode
    profile = get_profile(
        cfg.get("profile", settings.default_research_profile),
        tone=cfg.get("tone"),
    )

    await _persist_prefs(store, user_id, cfg, settings.default_research_profile)
    text, has_warn = await build_config_text(cfg, profile, store)
    await callback.message.edit_text(
        text,
        reply_markup=get_config_keyboard(cfg, profile, has_warn),
        parse_mode="HTML",
    )
    label = REPORT_TYPE_LABELS.get(new_mode, new_mode)
    await callback.answer(f"Режим: {label}")


@router.callback_query(F.data.startswith("set_tone_"))
async def cb_set_tone(
    callback: CallbackQuery,
    settings: Settings,
    user_configs: dict,
    store: Optional[StoreService] = None,
):
    user_id = callback.from_user.id
    new_tone = callback.data.replace("set_tone_", "")
    if new_tone not in VALID_TONES:
        await callback.answer("Неизвестный тон")
        return

    cfg = user_configs.setdefault(user_id, {})
    cfg["tone"] = new_tone
    cfg["tone_manually_set"] = True
    profile = get_profile(
        cfg.get("profile", settings.default_research_profile),
        tone=new_tone,
    )

    await _persist_prefs(store, user_id, cfg, settings.default_research_profile)
    text, has_warn = await build_config_text(cfg, profile, store)
    await callback.message.edit_text(
        text,
        reply_markup=get_config_keyboard(cfg, profile, has_warn),
        parse_mode="HTML",
    )
    await callback.answer(f"Тон: {new_tone}")


@router.callback_query(F.data.startswith("set_source_"))
async def cb_set_source(
    callback: CallbackQuery,
    settings: Settings,
    user_configs: dict,
    store: Optional[StoreService] = None,
):
    user_id = callback.from_user.id
    new_src = callback.data.replace("set_source_", "")
    cfg = user_configs.setdefault(user_id, {})
    cfg["report_source"] = new_src
    profile = get_profile(
        cfg.get("profile", settings.default_research_profile),
        tone=cfg.get("tone"),
    )

    await _persist_prefs(store, user_id, cfg, settings.default_research_profile)
    text, has_warn = await build_config_text(cfg, profile, store)
    await callback.message.edit_text(
        text,
        reply_markup=get_config_keyboard(cfg, profile, has_warn),
        parse_mode="HTML",
    )
    await callback.answer(f"Источник: {new_src}")


@router.callback_query(F.data == "reformulate_query")
async def cb_reformulate_query(callback: CallbackQuery, state: FSMContext, user_configs: dict):
    user_id = callback.from_user.id
    if user_id in user_configs:
        user_configs[user_id]["query"] = ""
    await state.clear()
    await callback.message.edit_text(
        "✍️ <b>Переформулируйте тему исследования:</b>\n\n"
        "Отправьте в чат одно конкретное сообщение с темой исследования "
        "(без проектирования топологий и без объединения нескольких несвязанных тем).",
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "cancel_config")
async def cb_cancel_config(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("❌ Исследование отменено.")
    await callback.answer()
