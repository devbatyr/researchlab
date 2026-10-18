import re
from typing import Optional

# System Design heuristics
_SYSTEM_DESIGN_PATTERNS = [
    re.compile(r"\bспроектируй\w*", re.IGNORECASE),
    re.compile(r"\bпроектирован\w+\s+(систем\w+|архитектур\w+|сервис\w+|топологи\w+)", re.IGNORECASE),
    re.compile(r"\bтопологи\w+", re.IGNORECASE),
    re.compile(r"\bразбей\w*\s+(систем\w+\s+)?на\s+сло[иея]\w*", re.IGNORECASE),
    re.compile(r"\bсло[иея]\s+архитектур\w+", re.IGNORECASE),
    re.compile(r"\bархитектурн\w+\s+сло[иея]\w*", re.IGNORECASE),
    re.compile(r"\b(c4|с4)\b(\s+(model|модел\w+|диаграмм\w+))?", re.IGNORECASE),
    re.compile(r"\bсхем\w+\s+связей\b", re.IGNORECASE),
    re.compile(r"\bматриц\w+\s+взаимодействи\w+", re.IGNORECASE),
    re.compile(r"\bdesign\s+(a\s+|the\s+)?(system|architecture|service|pipeline|topology)\b", re.IGNORECASE),
    re.compile(r"\bsystem\s+design\b", re.IGNORECASE),
    re.compile(r"\btopolog(y|ies)\b", re.IGNORECASE),
    re.compile(r"\bbreak\s+(the\s+)?(system\s+)?into\s+layers\b", re.IGNORECASE),
    re.compile(r"\barchitectural\s+layers\b", re.IGNORECASE),
    re.compile(r"\binteraction\s+matrix\b", re.IGNORECASE),
    re.compile(r"\bconnection\s+diagram\b", re.IGNORECASE),
]

# Multi-topic heuristics (P16)
_MULTI_TOPIC_PATTERNS = [
    re.compile(r"\bальтернативный\s+вариант\b", re.IGNORECASE),
    re.compile(r"\bальтернативный\s+сценарий\b", re.IGNORECASE),
    re.compile(r"\bили\s+же\b", re.IGNORECASE),
    re.compile(r"\bили\s+как\s+вариант\b", re.IGNORECASE),
    re.compile(r"\bвариант\s+[23]\b", re.IGNORECASE),
    re.compile(r"\bvariant\s+[23]\b", re.IGNORECASE),
    re.compile(r"\balternative\s+(option|variant|scenario)\b", re.IGNORECASE),
    re.compile(r"\bor\s+alternatively\b", re.IGNORECASE),
]

SYSTEM_DESIGN_WARNING = (
    "⚠️ <b>Внимание:</b> запрос похож на проектирование целевой системы "
    "(топология, слои, синтез схемы связей). Лаборатория предназначена "
    "для глубокого исследования изолированных технологий и их лимитов. "
    "Отчёт сосредоточится на эмпирических фактах и ограничениях компонентов."
)

MULTI_TOPIC_WARNING = (
    "⚠️ <b>Внимание:</b> в запросе похоже несколько исследований — "
    "отчёт по каждому выйдет поверхностным. Лучше одна тема — один прогон."
)


# MP-53: a visual request (the model writes text and tables, it does not draw). A note, not a warning: it does not block the run.
# «graph» also matches «graph database»: a note there is accepted as it is (the text is only a hint).
VISUAL_NOTE = "ℹ️ модель не рисует; будет таблица/формула"
_VISUAL_PATTERNS = [
    re.compile(r"\btiming\s+diagrams?\b", re.IGNORECASE),
    re.compile(r"\bpinouts?\b", re.IGNORECASE),
    re.compile(r"\bcharts?\b", re.IGNORECASE),
    re.compile(r"\bgraphs?\b", re.IGNORECASE),
    re.compile(r"\bschematics?\b", re.IGNORECASE),
    re.compile(r"\bwaveforms?\b", re.IGNORECASE),
]


def check_visual_request(query: str) -> Optional[str]:
    """The note for a topic that asks for a drawing (MP-53); None otherwise. Does not count as a warning."""
    if not query:
        return None
    if any(p.search(query) for p in _VISUAL_PATTERNS):
        return VISUAL_NOTE
    return None


def check_system_design(query: str) -> Optional[str]:
    """Check if query requests full system design or topology synthesis.

    Returns warning message if detected, None otherwise.
    The word 'архитектура' alone is NOT a marker.
    """
    if not query:
        return None
    for pattern in _SYSTEM_DESIGN_PATTERNS:
        if pattern.search(query):
            return SYSTEM_DESIGN_WARNING
    return None


def check_multi_topic(query: str) -> Optional[str]:
    """Check if query bundles multiple research topics (P16).

    Returns warning message if detected, None otherwise.
    """
    if not query:
        return None
    for pattern in _MULTI_TOPIC_PATTERNS:
        if pattern.search(query):
            return MULTI_TOPIC_WARNING

    # Check for multiple question sentences with distinct substance (P28)
    parts = query.split("?")
    question_sentences = [
        s.strip() for s in parts[:-1] if len(s.strip()) >= 15
    ]
    if len(question_sentences) >= 2:
        return MULTI_TOPIC_WARNING

    return None

