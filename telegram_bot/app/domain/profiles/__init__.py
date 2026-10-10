"""Specialized Research Profiles & Tone Matrix for Local Autonomous Research Lab.

Defines expert roles, subquery generation guidance, and strict engineering report rules
loaded from YAML configurations, supporting Russian and English modes with tone-specific
search and reporting matrices.
"""

import logging
from glob import glob
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml  # type: ignore[import-untyped]

logger = logging.getLogger("researchlab-profiles")

DEFAULT_PROFILE_ID = "systems"
VALID_TONES = ("Objective", "Critical", "Explanatory", "Analytical")
PROFILE_ORDER = ("systems", "hardware", "local_ai", "due_diligence", "general")

_PROFILES_DIR = Path(__file__).parent
_RAW_PROFILES: Dict[str, Dict[str, Any]] = {}


def _load_raw_profiles() -> Dict[str, Dict[str, Any]]:
    global _RAW_PROFILES
    if _RAW_PROFILES:
        return _RAW_PROFILES

    profiles: Dict[str, Dict[str, Any]] = {}
    yaml_files = glob(str(_PROFILES_DIR / "*.yaml"))
    if not yaml_files:
        raise RuntimeError(f"No profile YAML files found in {_PROFILES_DIR}")

    for yf in sorted(yaml_files):
        try:
            with open(yf, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
                if not isinstance(data, dict) or "id" not in data:
                    raise RuntimeError(f"Invalid profile YAML structure in {yf}")
                profiles[data["id"]] = data
        except Exception as e:
            logger.error(f"Failed to load profile YAML from {yf}: {e}")
            raise RuntimeError(f"Failed to load profile YAML from {yf}: {e}") from e

    for req_id in PROFILE_ORDER:
        if req_id not in profiles:
            raise RuntimeError(f"Required profile '{req_id}' is missing from {_PROFILES_DIR}")

    _RAW_PROFILES = profiles
    return _RAW_PROFILES


def build_universal_rules(language: str = "russian", tone: str = "Analytical") -> str:
    is_ru = (language.lower() == "russian")
    is_obj = (tone.lower() == "objective")
    is_exp = (tone.lower() == "explanatory")

    if is_ru:
        rules = [
            "КРИТИЧЕСКИЕ ИНЖЕНЕРНЫЕ ПРАВИЛА (ОБЯЗАТЕЛЬНО К ИСПОЛНЕНИЮ):",
            "",
            "1. СТРОГОЕ РАЗГРАНИЧЕНИЕ ИССЛЕДОВАНИЯ И ПРОЕКТИРОВАНИЯ (NO SYSTEM DESIGN / NO TOPOLOGY SYNTHESIS):",
            "- Категорически ЗАПРЕЩЕНО самостоятельно синтезировать архитектурную топологию системы, рисовать схемы связей, строить матрицы взаимодействий узлов («Node A -> Protocol -> Node B») или советовать, как соединять компоненты между собой.",
            "- Запрещено придумывать клиент-серверные сценарии и сквозные пайплайны, если они явно не запрошены как объект исследования существующего канонического open-source решения.",
            "- Твой фокус — СТРОГО на характеристиках, лимитах и эксплуатационных рисках ИЗОЛИРОВАННЫХ компонентов.",
            "- Данный агент является ИСКЛЮЧИТЕЛЬНО исследователем фактов и каталогизатором ограничений. Не проектируй целевую систему, не придумывай C4-диаграммы и архитектурную топологию!",
            "",
            "2. ЯЗЫК ОТЧЕТА:",
            "Весь отчет должен быть написан СТРОГО НА РУССКОМ ЯЗЫКЕ (включая все заголовки, выводы и ячейки таблиц). Цитаты источников переводить на язык отчёта (не оставлять фрагменты на английском в русском отчёте). Никаких непереведенных фрагментов или иероглифов.",
            "",
        ]

        if is_obj:
            rules.extend([
                "3. ОБЪЕКТИВНАЯ СПЕЦИФИКАЦИЯ (OBJECTIVE SPECIFICATION):",
                "Для тона Objective правило запрета оценочных суждений превалирует над запретом мнимого баланса. Отражай только объективные технические характеристики, документальные спецификации и архитектурные параметры каждой исследуемой сущности без авторских субъективных оценок и ранжирования.",
                "",
            ])
        else:
            rules.extend([
                "3. ЗАПРЕТ «МНИМОЙ СИММЕТРИИ» (NO FALSE BALANCE):",
                "Категорически избегай мнимого баланса и ложной равнозначности. Если одна из исследуемых технологий объективно уступает по архитектуре, безопасности памяти, надежности, поддержке стандартов или активности разработки — сделай прямой бескомпромиссный вывод без попыток искусственно сгладить углы или написать дипломатичное «выбирайте по вкусу / обе хороши».",
                "",
            ])

        rules.extend([
            "4. ПРАВИЛО «ОТСУТСТВИЕ ДАННЫХ — ТОЖЕ ФАКТ» (EXPLICIT ABSENCE OF EVIDENCE):",
            "Если в верифицированных источниках нет конкретных эмпирических цифр, регистров, адресов или бенчмарков под заданные параметры, СТРОГО ЗАПРЕЩЕНО делать предположения из памяти модели или лить воду.",
            "Напиши прямо каноническую фразу: «В найденных источниках данные не приведены».",
            "Категорически запрещено выдумывать эксплуатационные риски или отказы (память утечка и т.п.) — приводить только те риски, которые явно описаны в собранных источниках.",
            "После этого проведи декомпозицию на уровне физических механизмов и ограничений компонента.",
            "",
            "5. СООТВЕТСТВИЕ СПЕЦИФИКАЦИЯМ И СТАНДАРТАМ (SPECIFICATION PARITY):",
            "Всегда сопоставляй полноту реализации официальных стандартов и RFC. Анализируй не только сам факт сборки, но и поддержку продвинутых фичей спецификации.",
            "",
        ])

        if is_exp:
            rules.extend([
                "6. ОТСУТСТВИЕ ВОДЫ (NO TRIVIAL DEFINITIONS / EXPLANATION PERMITTED):",
                "Базовые исторические справки уровня Википедии («Kafka — это распределенный брокер...») по-прежнему запрещены. Однако подробное, наглядное объяснение физических механизмов работы компонента, низкоуровневых принципов и математических моделей разрешено и приветствуется.",
                "",
            ])
        else:
            rules.extend([
                "6. ОТСУТСТВИЕ ВОДЫ И БАНАЛЬНЫХ ОПРЕДЕЛЕНИЙ (ZERO FLUFF & NO TRIVIAL DEFINITIONS):",
                "Запрещены вводные исторические справки уровня Википедии («Kafka — это распределенный брокер, созданный в LinkedIn...»). Сразу переходи к техническому анализу и метрикам.",
                "",
            ])

        rules.extend([
            "7. ИСПОЛЬЗОВАНИЕ ФОРМУЛ LATEX:",
            "В отчёте разрешено и приветствуется использование стандартных формул в формате LaTeX ($formula$ для строчных и $$formula$$ для выключных формул).",
        ])

    else:
        rules = [
            "CRITICAL ENGINEERING DIRECTIVES (MANDATORY):",
            "",
            "1. STRICT SEPARATION OF RESEARCH AND DESIGN (NO SYSTEM DESIGN / NO TOPOLOGY SYNTHESIS):",
            "- You are CATEGORICALLY FORBIDDEN from independently synthesizing system architecture topologies, drawing connection diagrams, constructing node interaction matrices (\"Node A -> Protocol -> Node B\"), or recommending how components should be linked together.",
            "- Never invent hypothetical client-server scenarios or end-to-end integration pipelines unless explicitly requested as an empirical study of an existing canonical open-source project.",
            "- Your focus is STRICTLY on the characteristics, boundaries, and operational risks of ISOLATED components.",
            "- This agent acts EXCLUSIVELY as an empirical fact-checker and constraint cataloger. Do not synthesize target topologies or C4 diagrams!",
            "",
            "2. LANGUAGE:",
            "The entire report must be written STRICTLY IN ENGLISH (including all section titles, table cells, and conclusions). Translate any non-English quotes into English.",
            "",
        ]

        if is_obj:
            rules.extend([
                "3. OBJECTIVE SPECIFICATION:",
                "For Objective tone, strict factual specification takes precedence over false balance directives. Present purely objective technical characteristics, documentation parameters, and architectural boundaries without author ranking or evaluative bias.",
                "",
            ])
        else:
            rules.extend([
                "3. NO FALSE BALANCE:",
                "Avoid artificial balance or false equivalence. If one of the technologies is objectively inferior in architecture, memory safety, reliability, standards compliance, or maintenance status, state a direct, uncompromising technical conclusion without diplomatic hedges (\"both are good, pick according to taste\").",
                "",
            ])

        rules.extend([
            "4. EXPLICIT ABSENCE OF EVIDENCE:",
            "If verified primary sources lack concrete empirical benchmarks, registers, or metrics for specified parameters, DO NOT make up estimates from model memory or write vague fluff.",
            "State explicitly: \"Data is not provided in verified sources\" (\"В найденных источниках данные не приведены\").",
            "Describe risks and failures ONLY if they are explicitly documented in gathered sources (do not invent unreferenced failure modes).",
            "Follow up immediately with first-principles decomposition of physical mechanisms and component limits.",
            "",
            "5. SPECIFICATION PARITY:",
            "Always evaluate protocol specification compliance and completeness. Analyze advanced protocol features, not just basic connectivity.",
            "",
        ])

        if is_exp:
            rules.extend([
                "6. ZERO FLUFF (NO TRIVIAL DEFINITIONS / EXPLANATION PERMITTED):",
                "Introductory Wikipedia-level trivia remains forbidden. However, comprehensive, step-by-step explanations of physical component mechanisms, low-level execution logic, and mathematical formulations are explicitly encouraged.",
                "",
            ])
        else:
            rules.extend([
                "6. ZERO FLUFF & NO TRIVIAL DEFINITIONS:",
                "Skip introductory Wikipedia-level definitions (\"Kafka is a distributed message broker...\"). Jump straight to technical analysis, comparative matrices, and verified metrics.",
                "",
            ])

        rules.extend([
            "7. LATEX FORMULAS IN MARKDOWN:",
            "The report is permitted and encouraged to format mathematical equations using standard LaTeX syntax ($formula$ and $$formula$$).",
        ])

    return "\n".join(rules)


UNIVERSAL_ENGINEERING_RULES_RU = build_universal_rules(language="russian", tone="Analytical")
UNIVERSAL_ENGINEERING_RULES_EN = build_universal_rules(language="english", tone="Analytical")


def get_profile(
    profile_id: str,
    language: str = "russian",
    tone: Optional[str] = None
) -> Dict[str, Any]:
    """Retrieve profile by id, language ('russian' or 'english'), and tone."""
    raw_profiles = _load_raw_profiles()
    base = raw_profiles.get(profile_id) or raw_profiles.get(DEFAULT_PROFILE_ID, {})

    is_ru = (language.lower() == "russian")
    lang_suffix = "ru" if is_ru else "en"

    selected_tone = tone if (tone and tone in VALID_TONES) else base.get("recommended_tone", "Analytical")
    tones_map = base.get("tones", {})
    tone_data = tones_map.get(selected_tone, {})

    # Search directives are ALWAYS English (P20)
    base_guidance = base.get("base_subquery_guidance", "")
    tone_search_dir = tone_data.get("search_directive", "")
    combined_subquery_guidance = (
        f"{base_guidance}\n\nTone Directive ({selected_tone}):\n{tone_search_dir}"
        if tone_search_dir else base_guidance
    )

    # Report instructions assembly: profile requirements -> tone directive -> universal rules (P18, P19, P24)
    profile_reqs = base.get(f"report_requirements_{lang_suffix}", "").strip()
    tone_report_dir = tone_data.get(f"report_directive_{lang_suffix}", "").strip()
    universal_rules = build_universal_rules(language=language, tone=selected_tone)

    tone_header = f"Директива выбранного тона ({selected_tone}):" if is_ru else f"Selected Tone Directive ({selected_tone}):"
    parts = []
    if profile_reqs:
        parts.append(profile_reqs)
    if tone_report_dir:
        parts.append(f"- {tone_header}\n{tone_report_dir}")
    parts.append(universal_rules)

    combined_report_instructions = "\n\n".join(parts)

    return {
        "id": base.get("id", profile_id),
        "title": base.get("title", ""),
        "name": base.get(f"name_{lang_suffix}", base.get("name_ru", "")),
        "short_desc": base.get(f"short_desc_{lang_suffix}", base.get("short_desc_ru", "")),
        "agent_name": base.get("agent_name", ""),
        "role_prompt": base.get("role_prompt", ""),
        "recommended_tone": base.get("recommended_tone", "Analytical"),
        "tone": selected_tone,
        "language": "russian" if is_ru else "english",
        "focus_areas": base.get(f"focus_areas_{lang_suffix}", []),
        "subquery_guidance": combined_subquery_guidance,
        "report_instructions": combined_report_instructions,
        "report_instructions_ru": combined_report_instructions if is_ru else "",
        "report_instructions_en": combined_report_instructions if not is_ru else "",
        "tone_info": {
            "hint": tone_data.get(f"hint_{lang_suffix}", ""),
            "when": tone_data.get(f"when_{lang_suffix}", ""),
            "search_directive": tone_search_dir,
            "report_directive": tone_report_dir,
        },
        "tones": tones_map,
    }


def get_all_profiles() -> List[Dict[str, Any]]:
    """Return all available profiles in standard order."""
    raw = _load_raw_profiles()
    result = []
    for pid in PROFILE_ORDER:
        if pid in raw:
            result.append(get_profile(pid))
    for pid, data in raw.items():
        if pid not in PROFILE_ORDER:
            result.append(get_profile(pid))
    return result


class _ProfilesDict(dict):
    """Backwards-compatible dictionary interface for RESEARCH_PROFILES."""
    def __contains__(self, key: object) -> bool:
        raw = _load_raw_profiles()
        return key in raw

    def __getitem__(self, key: str) -> Dict[str, Any]:
        return get_profile(key)

    def get(self, key: str, default: Any = None) -> Any:
        raw = _load_raw_profiles()
        if key in raw:
            return get_profile(key)
        return default

    def values(self):
        return get_all_profiles()

    def keys(self):
        raw = _load_raw_profiles()
        return [p for p in PROFILE_ORDER if p in raw]

    def items(self):
        return [(p, get_profile(p)) for p in self.keys()]

    def __iter__(self):
        return iter(self.keys())

    def __len__(self):
        return len(self.keys())


RESEARCH_PROFILES = _ProfilesDict()
