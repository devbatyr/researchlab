from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from ..domain.profiles import get_all_profiles

REPORT_TYPE_LABELS = {
    "detailed_report": "Детальный отчёт",
    "research_report": "Стандартный отчёт",
    "outline_report": "Структурный план"
}

REPORT_SOURCE_LABELS = {
    "web": "🌐 Интернет",
    "my_docs": "📁 Мои документы"
}


def get_profiles_keyboard(current_profile_id: str) -> InlineKeyboardMarkup:
    buttons = []
    for p in get_all_profiles():
        pid = p["id"]
        title = p["title"]
        prefix = "✅ " if pid == current_profile_id else ""
        buttons.append([InlineKeyboardButton(text=f"{prefix}{title}", callback_data=f"set_profile_{pid}")])
    buttons.append([InlineKeyboardButton(text="◀️ Назад к настройкам", callback_data="back_to_config")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_config_keyboard(cfg: dict) -> InlineKeyboardMarkup:
    report_type = cfg.get("report_type", "detailed_report")
    type_label = REPORT_TYPE_LABELS.get(report_type, report_type)

    tone = cfg.get("tone", "Analytical")
    source = cfg.get("report_source", "web")
    source_label = REPORT_SOURCE_LABELS.get(source, source)

    buttons = [
        [
            InlineKeyboardButton(text=f"📊 Режим: {type_label}", callback_data="cycle_type"),
        ],
        [
            InlineKeyboardButton(text=f"🎭 Тон: {tone}", callback_data="cycle_tone"),
            InlineKeyboardButton(text=f"📂 Источник: {source_label}", callback_data="cycle_source"),
        ],
        [
            InlineKeyboardButton(text="🎯 Сменить исследовательский профиль", callback_data="menu_profiles")
        ],
        [
            InlineKeyboardButton(text="🚀 Начать исследование", callback_data="start_research"),
            InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_config")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)
