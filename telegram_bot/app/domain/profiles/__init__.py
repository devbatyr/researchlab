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


def build_universal_rules(language: str = "english", tone: str = "Analytical") -> str:
    is_obj = (tone.lower() == "objective")
    is_exp = (tone.lower() == "explanatory")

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
        "State explicitly: \"Not stated in the collected sources\".",
        "Describe risks and failures ONLY if they are explicitly documented in gathered sources (do not invent unreferenced failure modes such as 'memory leaks').",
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


UNIVERSAL_ENGINEERING_RULES_EN = build_universal_rules(language="english", tone="Analytical")
UNIVERSAL_ENGINEERING_RULES_RU = UNIVERSAL_ENGINEERING_RULES_EN


def get_profile(
    profile_id: str,
    language: str = "english",
    tone: Optional[str] = None
) -> Dict[str, Any]:
    """Retrieve profile by id and tone, using English research instructions (E2)."""
    raw_profiles = _load_raw_profiles()
    base = raw_profiles.get(profile_id) or raw_profiles.get(DEFAULT_PROFILE_ID, {})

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

    # Report instructions assembly: profile requirements -> tone directive -> universal rules (E2)
    profile_reqs = base.get("report_requirements_en", "").strip()
    tone_report_dir = tone_data.get("report_directive_en", "").strip()
    universal_rules = build_universal_rules(language="english", tone=selected_tone)

    tone_header = f"Selected Tone Directive ({selected_tone}):"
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
        "name": base.get("name_en", base.get("name_ru", "")),
        "name_ru": base.get("name_ru", ""),
        "name_en": base.get("name_en", ""),
        "short_desc": base.get("short_desc_ru", base.get("short_desc_en", "")),
        "short_desc_ru": base.get("short_desc_ru", ""),
        "short_desc_en": base.get("short_desc_en", ""),
        "agent_name": base.get("agent_name", ""),
        "role_prompt": base.get("role_prompt", ""),
        "recommended_tone": base.get("recommended_tone", "Analytical"),
        "tone": selected_tone,
        "language": "english",
        "focus_areas": base.get("focus_areas_en", []),
        "subquery_guidance": combined_subquery_guidance,
        "report_instructions": combined_report_instructions,
        "report_instructions_en": combined_report_instructions,
        "report_instructions_ru": combined_report_instructions,
        "tone_info": {
            "hint": tone_data.get("hint_ru", tone_data.get("hint_en", "")),
            "when": tone_data.get("when_ru", tone_data.get("when_en", "")),
            "hint_ru": tone_data.get("hint_ru", ""),
            "hint_en": tone_data.get("hint_en", ""),
            "when_ru": tone_data.get("when_ru", ""),
            "when_en": tone_data.get("when_en", ""),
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
