import pytest
from pydantic import ValidationError
from app.config import Settings


def test_config_parsing_allowed_user_ids():
    s = Settings(
        telegram_bot_token="test_token",
        telegram_allowed_user_ids="123, 456, 789"
    )
    assert s.telegram_allowed_user_ids == {123, 456, 789}


def test_config_int_allowed_user_ids():
    s = Settings(
        telegram_bot_token="test_token",
        telegram_allowed_user_ids=212469653
    )
    assert s.telegram_allowed_user_ids == {212469653}


def test_config_empty_allowed_user_ids():
    s = Settings(
        telegram_bot_token="test_token",
        telegram_allowed_user_ids=""
    )
    assert s.telegram_allowed_user_ids == set()


def test_config_missing_bot_token_raises():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, telegram_bot_token="")


def test_config_upload_allowed_ext():
    s = Settings(
        telegram_bot_token="test_token",
        upload_allowed_ext=".PDF, .DOCX, .md"
    )
    assert s.upload_allowed_ext == {".pdf", ".docx", ".md"}


def test_config_defaults():
    s = Settings(telegram_bot_token="test_token")
    assert s.max_concurrent_runs == 1
    assert s.prompt_context_share == 0.5
    assert s.chars_per_token == 3.0
    assert s.default_research_profile == "systems"
    assert s.min_report_chars == 500
