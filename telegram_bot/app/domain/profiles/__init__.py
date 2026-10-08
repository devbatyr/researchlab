"""Specialized Research Profiles & Tone Matrix for Local Autonomous Research Lab.

Defines expert roles, subquery generation guidance, and strict engineering report rules
loaded from YAML configurations, supporting Russian and English modes with tone-specific
search and reporting matrices.
"""

import logging
from glob import glob
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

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
    for yf in sorted(yaml_files):
        try:
            with open(yf, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
                if isinstance(data, dict) and "id" in data:
                    profiles[data["id"]] = data
        except Exception as e:
            logger.error(f"Failed to load profile YAML from {yf}: {e}")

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
            "- Твой фокус — СТРОГО на характеристиках и лимитах ИЗОЛИРОВАННЫХ компонентов:",
            "  * Пределы пропускной способности (throughput ceiling) и точка насыщения (saturation threshold).",
            "  * Профиль потребления памяти (heap vs off-heap, buffers, fragmentation) и аллокации CPU.",
            "  * Модель многопоточности и асинхронности рантайма (thread-per-core, event loop, worker pool, cooperative scheduling).",
            "  * Протокольные накладные расходы и ограничения форматов сериализации.",
            "  * Лимиты буферизации, требования к размеру пачек (batch sizing) и задержке (linger/flush latency).",
            "  * Поведение при перегрузке, профили деградации и механизмы backpressure.",
            "  * Известные точки отказа (single points of failure, crash bugs, memory leaks) и эксплуатационные риски.",
            "- ДВУХЗВЕННЫЙ КОНВЕЙЕР: Данный агент является ИСКЛЮЧИТЕЛЬНО исследователем фактов и каталогизатором ограничений. Проектированием целевой системы, топологий, C4-диаграмм и интеграционных паттернов занимается отдельный внешний Архитектурный Агент. Не подменяй архитектора и не додумывай архитектурную топологию!",
            "",
            "2. ЯЗЫК ОТЧЕТА:",
            "Весь отчет должен быть написан СТРОГО НА РУССКОМ ЯЗЫКЕ (включая все заголовки, выводы и ячейки таблиц). Никаких непереведенных фрагментов или иероглифов.",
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
            "Если в верифицированных источниках нет конкретных эмпирических цифр или бенчмарков под заданные параметры (например, точных замеров RAM на 50 000 подключений), СТРОГО ЗАПРЕЩЕНО делать предположения с потолка или лить воду.",
            "Напиши прямо: «Публичные верифицированные бенчмарки на X соединений/нагрузку отсутствуют».",
            "После этого проведи ДЕКОМПОЗИЦИЮ НА УРОВНЕ АРХИТЕКТУРЫ ОС И РАНТАЙМА (потоковая модель, лимиты ядра Linux, сокетные буферы, backpressure).",
            "",
            "5. РАЗДЕЛЕНИЕ ОБЕРТКИ И КОРНЕВОГО ЯДРА (FFI VS CORE ATTRIBUTION):",
            "При анализе библиотек-оберток (FFI / bindings) строго разграничивай проблемы и баги самого крейта/обертки и корневого C/C++ ядра. При цитировании issues/PR указывай точный репозиторий и корень проблемы.",
            "",
            "6. СООТВЕТСТВИЕ СПЕЦИФИКАЦИЯМ И СТАНДАРТАМ (SPECIFICATION PARITY):",
            "Всегда сопоставляй полноту реализации официальных стандартов и RFC. Анализируй не только сам факт сборки, но и поддержку продвинутых фичей спецификации.",
            "",
        ])

        if is_exp:
            rules.extend([
                "7. ОТСУТСТВИЕ ВОДЫ (NO TRIVIAL DEFINITIONS / EXPLANATION PERMITTED):",
                "Базовые исторические справки уровня Википедии («Kafka — это распределенный брокер...») по-прежнему запрещены. Однако подробное, наглядное объяснение физических механизмов, низкоуровневых принципов работы, архитектурных диаграмм и математических моделей разрешено и приветствуется.",
                "",
            ])
        else:
            rules.extend([
                "7. ОТСУТСТВИЕ ВОДЫ И БАНАЛЬНЫХ ОПРЕДЕЛЕНИЙ (ZERO FLUFF & NO TRIVIAL DEFINITIONS):",
                "Запрещены вводные исторические справки уровня Википедии («Kafka — это распределенный брокер, созданный в LinkedIn...»). Сразу переходи к техническому анализу, архитектурным схемам и метрикам.",
                "",
            ])

        rules.extend([
            "8. ИСПОЛЬЗОВАНИЕ ФОРМУЛ LATEX:",
            "В отчёте разрешено и приветствуется использование стандартных формул в формате LaTeX ($formula$ для строчных и $$formula$$ для выключных формул).",
        ])

    else:
        rules = [
            "CRITICAL ENGINEERING DIRECTIVES (MANDATORY):",
            "",
            "1. STRICT SEPARATION OF RESEARCH AND DESIGN (NO SYSTEM DESIGN / NO TOPOLOGY SYNTHESIS):",
            "- You are CATEGORICALLY FORBIDDEN from independently synthesizing system architecture topologies, drawing connection diagrams, constructing node interaction matrices (\"Node A -> Protocol -> Node B\"), or recommending how components should be linked together.",
            "- Never invent hypothetical client-server scenarios or end-to-end integration pipelines unless explicitly requested as an empirical study of an existing canonical open-source project.",
            "- Your focus is STRICTLY on the characteristics and boundaries of ISOLATED components:",
            "  * Throughput ceilings and saturation thresholds.",
            "  * Memory consumption profiles (heap vs off-heap, buffers, fragmentation) and CPU allocation costs.",
            "  * Threading and asynchronous runtime models (thread-per-core, event loops, worker pools, cooperative scheduling).",
            "  * Protocol overhead and serialization format limits.",
            "  * Buffering constraints, batch sizing requirements, and flush/linger latency trade-offs.",
            "  * Behavior under saturation, degradation profiles, and backpressure mechanisms.",
            "  * Proven single points of failure, crash bugs, memory leaks, and operational risks.",
            "- TWO-STAGE PIPELINE: This agent acts EXCLUSIVELY as an empirical fact-checker and constraint cataloger. Designing target topologies, C4 diagrams, and integration patterns is the sole responsibility of a separate downstream Architecture Agent. Do not hallucinate system architectures or synthesize topologies!",
            "",
            "2. LANGUAGE:",
            "The entire report must be written STRICTLY IN ENGLISH (including all section titles, table cells, and conclusions).",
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
            "If verified primary sources lack concrete empirical benchmarks for specified parameters (e.g. RAM usage at 50,000 persistent connections), DO NOT make up estimates or write vague fluff.",
            "State explicitly: \"Public verified benchmarks for X connections/load are unavailable.\"",
            "Follow up immediately with FIRST-PRINCIPLES DECOMPOSITION AT OS & RUNTIME LEVEL (threading model, Linux kernel limits, socket buffers, backpressure).",
            "",
            "5. FFI VS CORE ATTRIBUTION:",
            "When evaluating wrapper crates/bindings, strictly distinguish issues in the wrapper crate from bugs in the underlying C/C++ core library. When citing issues or PRs, indicate whether the root cause is in the native C runtime or the wrapper layer.",
            "",
            "6. SPECIFICATION PARITY:",
            "Always evaluate protocol specification compliance and completeness. Analyze advanced protocol features, not just basic connectivity.",
            "",
        ])

        if is_exp:
            rules.extend([
                "7. ZERO FLUFF (NO TRIVIAL DEFINITIONS / EXPLANATION PERMITTED):",
                "Introductory Wikipedia-level trivia remains forbidden. However, comprehensive, step-by-step explanations of physical mechanisms, low-level execution logic, and mathematical formulations are explicitly encouraged.",
                "",
            ])
        else:
            rules.extend([
                "7. ZERO FLUFF & NO TRIVIAL DEFINITIONS:",
                "Skip introductory Wikipedia-level definitions (\"Kafka is a distributed message broker...\"). Jump straight to architectural teardowns, comparative matrices, and verified metrics.",
                "",
            ])

        rules.extend([
            "8. LATEX FORMULAS IN MARKDOWN:",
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

    base_guidance = base.get(f"base_subquery_guidance_{lang_suffix}", "")
    tone_search_dir = tone_data.get(f"search_directive_{lang_suffix}", "")
    combined_subquery_guidance = (
        f"{base_guidance}\n\nTone Directive ({selected_tone}):\n{tone_search_dir}"
        if tone_search_dir else base_guidance
    )

    tone_report_dir = tone_data.get(f"report_directive_{lang_suffix}", "")
    universal_rules = build_universal_rules(language=language, tone=selected_tone)
    header_title = "ТРЕБОВАНИЯ К ОТЧЕТУ:" if is_ru else "REPORT REQUIREMENTS:"
    tone_header = f"Директива выбранного тона ({selected_tone}):" if is_ru else f"Selected Tone Directive ({selected_tone}):"

    combined_report_instructions = (
        f"{header_title}\n"
        f"- {tone_header}\n{tone_report_dir}\n\n"
        f"{universal_rules}"
    )

    universal_rules_ru = build_universal_rules(language="russian", tone=selected_tone)
    universal_rules_en = build_universal_rules(language="english", tone=selected_tone)

    report_inst_ru = (
        f"ТРЕБОВАНИЯ К ОТЧЕТУ:\n"
        f"- Директива выбранного тона ({selected_tone}):\n{tone_data.get('report_directive_ru', '')}\n\n"
        f"{universal_rules_ru}"
    )
    report_inst_en = (
        f"REPORT REQUIREMENTS:\n"
        f"- Selected Tone Directive ({selected_tone}):\n{tone_data.get('report_directive_en', '')}\n\n"
        f"{universal_rules_en}"
    )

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
        "report_instructions_ru": report_inst_ru,
        "report_instructions_en": report_inst_en,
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
