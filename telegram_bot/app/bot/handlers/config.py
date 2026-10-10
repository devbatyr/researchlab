import logging
from typing import Optional

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from ...config import Settings
from ...domain.profiles import get_profile
from ...services.delivery import escape_html
from ...services.store import StoreService
from ..keyboards import REPORT_TYPE_LABELS, get_config_keyboard, get_profiles_keyboard
from ..texts import PROFILES_MENU_TEXT

logger = logging.getLogger("researchlab-handlers-config")
router = Router()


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
        text = (
            f"🎯 <b>Тема исследования:</b>\n<i>«{escape_html(query)}»</i>\n\n"
            f"Выбран профиль: <b>{escape_html(profile['title'])}</b>\n"
            f"Настройте параметры ниже и нажмите <b>«Начать исследование»</b>:"
        )
        await callback.message.edit_text(text, reply_markup=get_config_keyboard(cfg), parse_mode="HTML")
    else:
        text = (
            f"✅ Профиль по умолчанию изменен на: <b>{escape_html(profile['title'])}</b>\n\n"
            f"<i>{escape_html(profile['short_desc'])}</i>\n\n"
            "Отправьте мне любую тему для запуска исследования."
        )
        await callback.message.edit_text(text, parse_mode="HTML")
    await callback.answer(f"Выбран профиль: {profile['title']}")


@router.callback_query(F.data == "back_to_config")
async def cb_back_to_config(callback: CallbackQuery, settings: Settings, user_configs: dict):
    user_id = callback.from_user.id
    cfg = user_configs.setdefault(user_id, {})
    query = cfg.get("query", "Исследование")
    profile = get_profile(cfg.get("profile", settings.default_research_profile))
    text = (
        f"🎯 <b>Тема исследования:</b>\n<i>«{escape_html(query)}»</i>\n\n"
        f"Профиль: <b>{escape_html(profile['title'])}</b>\n"
        f"Настройте параметры ниже и нажмите <b>«Начать исследование»</b>:"
    )
    await callback.message.edit_text(text, reply_markup=get_config_keyboard(cfg), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "cycle_type")
async def cb_cycle_type(
    callback: CallbackQuery,
    settings: Settings,
    user_configs: dict,
    store: Optional[StoreService] = None,
):
    user_id = callback.from_user.id
    cfg = user_configs.setdefault(user_id, {})
    types_cycle = ["detailed_report", "research_report", "outline_report"]
    cur = cfg.get("report_type", "detailed_report")
    idx = (types_cycle.index(cur) + 1) % len(types_cycle) if cur in types_cycle else 0
    cfg["report_type"] = types_cycle[idx]
    await _persist_prefs(store, user_id, cfg, settings.default_research_profile)
    await callback.message.edit_reply_markup(reply_markup=get_config_keyboard(cfg))
    label = REPORT_TYPE_LABELS.get(cfg["report_type"], cfg["report_type"])
    await callback.answer(f"Выбран: {label}")


@router.callback_query(F.data == "cycle_tone")
async def cb_cycle_tone(
    callback: CallbackQuery,
    settings: Settings,
    user_configs: dict,
    store: Optional[StoreService] = None,
):
    user_id = callback.from_user.id
    cfg = user_configs.setdefault(user_id, {})
    tones_cycle = ["Analytical", "Objective", "Critical", "Explanatory"]
    cur = cfg.get("tone", "Analytical")
    idx = (tones_cycle.index(cur) + 1) % len(tones_cycle) if cur in tones_cycle else 0
    cfg["tone"] = tones_cycle[idx]
    cfg["tone_manually_set"] = True
    await _persist_prefs(store, user_id, cfg, settings.default_research_profile)
    await callback.message.edit_reply_markup(reply_markup=get_config_keyboard(cfg))
    await callback.answer()


@router.callback_query(F.data == "cycle_source")
async def cb_cycle_source(
    callback: CallbackQuery,
    settings: Settings,
    user_configs: dict,
    store: Optional[StoreService] = None,
):
    user_id = callback.from_user.id
    cfg = user_configs.setdefault(user_id, {})
    sources_cycle = ["web", "my_docs"]
    cur = cfg.get("report_source", "web")
    idx = (sources_cycle.index(cur) + 1) % len(sources_cycle) if cur in sources_cycle else 0
    cfg["report_source"] = sources_cycle[idx]
    await _persist_prefs(store, user_id, cfg, settings.default_research_profile)
    await callback.message.edit_reply_markup(reply_markup=get_config_keyboard(cfg))
    await callback.answer()


@router.callback_query(F.data == "cancel_config")
async def cb_cancel_config(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("❌ Исследование отменено.")
    await callback.answer()
