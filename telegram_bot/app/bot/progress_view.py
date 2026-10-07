from ..domain.models import ProgressSnapshot, Stage
from ..services.delivery import clip, escape_html


def is_milestone_log(text: str) -> bool:
    """Check if log text represents a major milestone requiring immediate UI update."""
    if not text:
        return False
    low = text.lower()
    return any(k in low for k in ["starting", "planning", "writing", "subtopic", "generating"])


def format_progress_message(query: str, profile_title: str, snapshot: ProgressSnapshot) -> str:
    clipped_output = clip(snapshot.last_log, 3500)
    stage_header = "🔬 <b>Идет исследование:</b>"
    if snapshot.stage == Stage.QUEUED:
        stage_header = "⏳ <b>В очереди на выполнение:</b>"
    elif snapshot.stage == Stage.PLANNING:
        stage_header = "🤔 <b>Планирование стратегии:</b>"
    elif snapshot.stage == Stage.COLLECTING:
        stage_header = "🌐 <b>Сбор и анализ источников:</b>"
    elif snapshot.stage == Stage.SYNTHESIS:
        stage_header = "✍️ <b>Синтез и написание отчёта:</b>"

    text = (
        f"{stage_header}\n"
        f"<i>«{escape_html(query)}»</i>\n\n"
        f"🎯 <b>Профиль:</b> {escape_html(profile_title)}\n"
    )

    if clipped_output:
        text += f"🔄 <b>Текущий шаг:</b>\n{escape_html(clipped_output)}"

    return text
