from typing import Any, Dict, Optional

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from ..domain.profiles import VALID_TONES, get_all_profiles, get_profile

REPORT_TYPE_LABELS = {
    "detailed_report": "Детальный отчёт",
    "research_report": "Краткий отчёт (Summary)",
    "outline_report": "Структурный план",
}

REPORT_SOURCE_LABELS = {
    "web": "🌐 Интернет",
    "my_docs": "📁 Мои документы",
    "hybrid": "📁+🌐 Документы и интернет",  # MP-61: documents first in the context, then the web
}

REPORT_MODES = [
    ("detailed_report", "Детальный (экспериментальный)"),
    ("research_report", "Краткий"),
    ("outline_report", "План"),
]


def get_profiles_keyboard(current_profile_id: str) -> InlineKeyboardMarkup:
    buttons = []
    for p in get_all_profiles():
        pid = p["id"]
        title = p["title"]
        prefix = "✅ " if pid == current_profile_id else ""
        buttons.append([InlineKeyboardButton(text=f"{prefix}{title}", callback_data=f"set_profile_{pid}")])
    buttons.append([InlineKeyboardButton(text="◀️ Назад к настройкам", callback_data="back_to_config")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_config_keyboard(
    cfg: Dict[str, Any],
    profile: Optional[Dict[str, Any]] = None,
    has_warning: bool = False,
) -> InlineKeyboardMarkup:
    profile_id = cfg.get("profile", "systems")
    if profile is None:
        profile = get_profile(profile_id)

    profile_title = profile.get("title", profile_id)
    rec_tone = profile.get("recommended_tone", "Analytical")
    cur_tone = cfg.get("tone", rec_tone)
    cur_mode = cfg.get("report_type", "detailed_report")
    cur_source = cfg.get("report_source", "web")

    buttons = []

    # Row 1: Profile selector
    buttons.append([
        InlineKeyboardButton(
            text=f"🎯 Профиль: {profile_title}",
            callback_data="menu_profiles",
        )
    ])

    # Row 2: Mode selector row (Detailed, Summary, Outline)
    mode_buttons = []
    for mode_id, mode_label in REPORT_MODES:
        active_mark = " ✓" if cur_mode == mode_id else ""
        mode_buttons.append(
            InlineKeyboardButton(
                text=f"{mode_label}{active_mark}",
                callback_data=f"set_mode_{mode_id}",
            )
        )
    buttons.append(mode_buttons)

    # Row 3 & 4: Tone buttons in 2x2 grid with ★ on recommended tone
    tone_row_1 = []
    tone_row_2 = []
    for idx, tone_name in enumerate(VALID_TONES):
        star = "★ " if tone_name == rec_tone else ""
        check = " ✓" if tone_name == cur_tone else ""
        btn = InlineKeyboardButton(
            text=f"{star}{tone_name}{check}",
            callback_data=f"set_tone_{tone_name}",
        )
        if idx < 2:
            tone_row_1.append(btn)
        else:
            tone_row_2.append(btn)
    buttons.append(tone_row_1)
    buttons.append(tone_row_2)

    # Row 5: Source selector row (Web vs My Docs)
    src_buttons = [
        InlineKeyboardButton(
            text=f"🌐 Интернет{' ✓' if cur_source == 'web' else ''}",
            callback_data="set_source_web",
        ),
        InlineKeyboardButton(
            text=f"📁 Мои документы{' ✓' if cur_source == 'my_docs' else ''}",
            callback_data="set_source_my_docs",
        ),
        InlineKeyboardButton(
            text=f"📁+🌐 Документы и интернет{' ✓' if cur_source == 'hybrid' else ''}",
            callback_data="set_source_hybrid",
        ),
    ]
    buttons.append(src_buttons)

    # Row 6: Action buttons (Launch, Reformulate if warning)
    action_row = [
        InlineKeyboardButton(text="🚀 Начать исследование", callback_data="start_research"),
    ]
    if has_warning:
        action_row.append(
            InlineKeyboardButton(text="✍️ Переформулировать", callback_data="reformulate_query")
        )
    buttons.append(action_row)

    # Row 7: Cancel
    buttons.append([
        InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_config")
    ])

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_delivery_keyboard(run_id: str) -> InlineKeyboardMarkup:
    """Action buttons attached to finished report: Repeat Critical, Change profile, Sources."""
    buttons = [
        [
            InlineKeyboardButton(text="🛡 Повторить с Critical", callback_data=f"repeat_critical_{run_id}"),
            InlineKeyboardButton(text="🎯 Другой профиль", callback_data=f"repeat_profile_{run_id}"),
        ],
        [
            InlineKeyboardButton(text="📂 Источники", callback_data=f"show_sources_{run_id}"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_deepen_keyboard(run_id: str, aspects: list) -> Optional[InlineKeyboardMarkup]:
    """MP-50: one button per aspect offered for deepening; the callback data is `dp:<run_id>:<index>` (never the text)."""
    from ..domain.deepen import deepen_callback

    if not run_id or not aspects:
        return None
    rows = [[InlineKeyboardButton(text=f"🔎 Углубить: {a[:40]}", callback_data=deepen_callback(run_id, i))] for i, a in enumerate(aspects[:4])]
    return InlineKeyboardMarkup(inline_keyboard=rows)


REPEAT_UPLOAD_PREFIX = "rd:"  # MP-52: «📎 Добавить документ и повторить» - rd:<run_id>
REPEAT_COMPARE_PREFIX = "rc:"  # MP-52: «🔁 Повторить и сравнить» - rc:<run_id>
UPLOAD_CANCEL = "rx"  # MP-52: the cancel of the wait for a document


def get_card_keyboard(run_id: str, aspects: list) -> Optional[InlineKeyboardMarkup]:
    """MP-52: the buttons under the report card: the two repeats, then the deepening buttons (MP-50), one keyboard, no duplicates.
    Every callback data is short: a prefix and the run id, the aspects by index."""
    from ..domain.deepen import deepen_callback

    if not run_id:
        return None
    rows = [
        [InlineKeyboardButton(text="📎 Добавить документ и повторить", callback_data=f"{REPEAT_UPLOAD_PREFIX}{run_id}")],
        [InlineKeyboardButton(text="🔁 Повторить и сравнить", callback_data=f"{REPEAT_COMPARE_PREFIX}{run_id}")],
    ]
    for i, a in enumerate(list(aspects or [])[:4]):
        rows.append([InlineKeyboardButton(text=f"🔎 Углубить: {a[:40]}", callback_data=deepen_callback(run_id, i))])
    return InlineKeyboardMarkup(inline_keyboard=rows)

