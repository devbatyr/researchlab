"""Backward compatibility shim delegating to app.domain.profiles."""
from app.domain.profiles import (
    DEFAULT_PROFILE_ID,
    RESEARCH_PROFILES,
    UNIVERSAL_ENGINEERING_RULES_EN,
    UNIVERSAL_ENGINEERING_RULES_RU,
    detect_language,
    get_all_profiles,
    get_profile,
)

__all__ = [
    "DEFAULT_PROFILE_ID",
    "RESEARCH_PROFILES",
    "UNIVERSAL_ENGINEERING_RULES_EN",
    "UNIVERSAL_ENGINEERING_RULES_RU",
    "detect_language",
    "get_all_profiles",
    "get_profile",
]
