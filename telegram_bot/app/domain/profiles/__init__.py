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
_DENY_FILE = "deny_domains.yaml"  # not a profile: a list shared by all profiles
_DENY_DOMAINS: List[str] = []


def load_deny_domains() -> List[str]:
    """Shared stop list (MP-12): shops, aggregators, video, social networks. Entries: host, or "name.*" for any suffix."""
    global _DENY_DOMAINS
    if _DENY_DOMAINS:
        return list(_DENY_DOMAINS)
    with open(_PROFILES_DIR / _DENY_FILE, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    domains = data.get("deny_domains") if isinstance(data, dict) else None
    if not isinstance(domains, list) or not all(isinstance(d, str) and d.strip() for d in domains):
        raise RuntimeError(f"Invalid {_DENY_FILE}: expected a non-empty list under 'deny_domains'")
    _DENY_DOMAINS = [d.strip().lower() for d in domains]
    return list(_DENY_DOMAINS)


def _load_raw_profiles() -> Dict[str, Dict[str, Any]]:
    global _RAW_PROFILES
    if _RAW_PROFILES:
        return _RAW_PROFILES

    profiles: Dict[str, Dict[str, Any]] = {}
    yaml_files = [f for f in glob(str(_PROFILES_DIR / "*.yaml")) if Path(f).name != _DENY_FILE]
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
    """Reporting rules common to all profiles (PU-2.1: <= 1200 chars, numbered rules, no caps-lock; rule 7 is MP-11)."""
    is_obj = (tone.lower() == "objective")
    is_exp = (tone.lower() == "explanatory")

    if is_obj:
        conclusions = (
            "3. Conclusions: state only what the sources say. No evaluative judgments, rankings, or recommendations; "
            "where the sources do not state something, say that it is unknown."
        )
    else:
        conclusions = (
            "3. Conclusions: draw a direct conclusion when the sources support it, without hedging or artificial "
            "balance; where they do not, say what is unknown."
        )
    if is_exp:
        style = (
            "5. Style: skip textbook definitions, but explain mechanisms, execution logic, and formulas step by step."
        )
    else:
        style = "5. Style: skip textbook definitions; go straight to the analysis and the verified metrics."

    rules = [
        "Reporting rules:",
        "1. Scope: describe isolated components only. Do not design systems, topologies, or integrations.",
        "2. Language: write everything in English, including headings and table cells; translate foreign-language quotes.",
        conclusions,
        "4. Missing data: if the collected sources do not state a value, write \"Not stated in the collected sources\". "
        "You may explain a mechanism in general terms, but every number, limit, register, flag, or function name must "
        "come from the sources with a [n] reference. Describe risks and failures only if the sources document them.",
        style,
        "6. Math: write equations in LaTeX ($formula$ and $$formula$$).",
        "7. Prefer the newest version of a document; name the version when a fact depends on it. "
        "Mailing-list/RFC proposals are not merged APIs \u2014 say so if you cite them.",
    ]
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
        "primary_domains": list(base.get("primary_domains") or []),
        "secondary_domains": list(base.get("secondary_domains") or []),
        "deny_domains": load_deny_domains(),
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
