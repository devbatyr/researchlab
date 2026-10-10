from ..domain.models import ProgressSnapshot, Stage
from ..services.delivery import clip, escape_html


def format_duration(seconds: float) -> str:
    """Format duration in seconds to human-readable string (e.g. 2м 15с)."""
    s = max(0, int(seconds))
    m, sec = divmod(s, 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h} ч {m:02d} мин {sec:02d} с"
    if m > 0:
        return f"{m} мин {sec:02d} с"
    return f"{sec} с"


def format_progress_message(
    query: str,
    profile_title: str,
    snapshot: ProgressSnapshot,
    elapsed_s: float = 0.0,
) -> str:
    """Format live progress status with stage checklist, metrics, and elapsed time."""
    cur_stage = snapshot.stage

    if cur_stage == Stage.QUEUED:
        return (
            f"⏳ <b>В очереди на выполнение:</b>\n"
            f"<i>«{escape_html(query)}»</i>\n\n"
            f"🎯 <b>Профиль:</b> {escape_html(profile_title)}\n\n"
            f"Ожидание освобождения ресурсов GPU..."
        )

    # Checklist icons & text
    def _stage_icon(st: Stage) -> str:
        if cur_stage.value > st.value:
            return "✅"
        if cur_stage == st:
            return "🔄"
        return "▫️"

    # Stage 1: Planning
    s1_icon = _stage_icon(Stage.PLANNING)
    s1_text = f"{s1_icon} <b>1. Планирование стратегии</b>"
    if cur_stage == Stage.PLANNING and snapshot.subqueries_total > 0:
        s1_text += f" ({snapshot.subqueries_done}/{snapshot.subqueries_total})"

    # Stage 2: Collecting
    s2_icon = _stage_icon(Stage.COLLECTING)
    s2_text = f"{s2_icon} <b>2. Сбор и анализ источников</b>"
    sources_cnt = len(snapshot.sources)
    if cur_stage == Stage.COLLECTING:
        sq_info = (
            f"{snapshot.subqueries_done}/{snapshot.subqueries_total}"
            if snapshot.subqueries_total > 0
            else f"{snapshot.subqueries_done}"
        )
        s2_text += f" (подзапросы: {sq_info}, источников: {sources_cnt})"
    elif cur_stage.value > Stage.COLLECTING.value and sources_cnt > 0:
        s2_text += f" (источников: {sources_cnt})"

    # Stage 3: Synthesis
    s3_icon = _stage_icon(Stage.SYNTHESIS)
    s3_text = f"{s3_icon} <b>3. Синтез и написание отчёта</b>"
    if cur_stage == Stage.SYNTHESIS and snapshot.subtopics_total > 0:
        s3_text += f" (разделы: {snapshot.subtopics_done}/{snapshot.subtopics_total})"

    elapsed_line = f"⏱ <b>Прошло времени:</b> {format_duration(elapsed_s)}"

    header = (
        f"🔬 <b>Идет исследование:</b>\n"
        f"<i>«{escape_html(query)}»</i>\n\n"
        f"🎯 <b>Профиль:</b> {escape_html(profile_title)}\n"
        f"{elapsed_line}\n\n"
        f"📋 <b>Этапы выполнения:</b>\n"
        f"{s1_text}\n"
        f"{s2_text}\n"
        f"{s3_text}"
    )

    clipped_output = clip(snapshot.last_log, 2000)
    if clipped_output:
        header += f"\n\n💬 <b>Текущий шаг:</b>\n<code>{escape_html(clipped_output)}</code>"

    return header
