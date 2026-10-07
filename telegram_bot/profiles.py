"""Backward compatibility shim delegating to app.domain.profiles and app.domain.language."""
from app.domain.language import detect_language
from app.domain.profiles import (
    DEFAULT_PROFILE_ID,
    RESEARCH_PROFILES,
    UNIVERSAL_ENGINEERING_RULES_EN,
    UNIVERSAL_ENGINEERING_RULES_RU,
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
