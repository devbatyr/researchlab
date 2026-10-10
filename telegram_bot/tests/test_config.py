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


def test_config_env_parsing_allowed_user_ids(monkeypatch):
    # Multiple IDs via env (B1 bug verification)
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "111,222")
    s = Settings(_env_file=None)
    assert s.telegram_allowed_user_ids == {111, 222}

    # Single ID via env
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "111")
    s2 = Settings(_env_file=None)
    assert s2.telegram_allowed_user_ids == {111}

    # Empty env
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "")
    s3 = Settings(_env_file=None)
    assert s3.telegram_allowed_user_ids == set()


def test_config_env_upload_allowed_ext(monkeypatch):
    # Multiple extensions via env (B1 bug verification)
    monkeypatch.setenv("UPLOAD_ALLOWED_EXT", ".pdf,.docx")
    s = Settings(_env_file=None)
    assert s.upload_allowed_ext == {".pdf", ".docx"}

    # Single extension via env
    monkeypatch.setenv("UPLOAD_ALLOWED_EXT", ".md")
    s2 = Settings(_env_file=None)
    assert s2.upload_allowed_ext == {".md"}


def test_config_default_bot_token():
    s = Settings(_env_file=None)
    assert s.telegram_bot_token == ""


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


import pytest
from unittest.mock import AsyncMock, MagicMock
from app.bot.handlers.config import cb_set_profile, cb_cycle_tone
from app.bot.handlers.research import handle_query


@pytest.mark.asyncio
async def test_p21_cb_set_profile_applies_recommended_tone():
    """P21: Selecting a profile updates cfg['tone'] to that profile's recommended_tone."""
    settings = Settings(telegram_bot_token="test")
    user_configs = {}
    user_id = 100

    callback = MagicMock()
    callback.from_user.id = user_id
    callback.data = "set_profile_hardware"
    callback.message.edit_text = AsyncMock()
    callback.answer = AsyncMock()

    await cb_set_profile(callback=callback, settings=settings, user_configs=user_configs, store=None)

    assert user_configs[user_id]["profile"] == "hardware"
    # Hardware's recommended tone is Objective
    assert user_configs[user_id]["tone"] == "Objective"
    assert user_configs[user_id]["tone_manually_set"] is False


@pytest.mark.asyncio
async def test_p21_cb_cycle_tone_marks_manual():
    """P21: Cycling tone flags tone_manually_set=True."""
    settings = Settings(telegram_bot_token="test")
    user_configs = {100: {"tone": "Objective"}}
    user_id = 100

    callback = MagicMock()
    callback.from_user.id = user_id
    callback.message.edit_reply_markup = AsyncMock()
    callback.answer = AsyncMock()

    await cb_cycle_tone(callback=callback, settings=settings, user_configs=user_configs, store=None)

    assert user_configs[user_id]["tone"] == "Critical"
    assert user_configs[user_id]["tone_manually_set"] is True


@pytest.mark.asyncio
async def test_p21_handle_query_defaults_to_recommended_tone():
    """P21: A new query defaults to the profile's recommended tone unless manually set."""
    settings = Settings(telegram_bot_token="test")
    user_configs = {100: {"profile": "local_ai", "tone_manually_set": False}}
    user_id = 100

    message = MagicMock()
    message.from_user.id = user_id
    message.text = "Новая тема про LLM"
    message.reply = AsyncMock()

    state = AsyncMock()
    runner = MagicMock()
    runner.is_running.return_value = False

    await handle_query(
        message=message,
        state=state,
        settings=settings,
        runner=runner,
        user_configs=user_configs,
        store=None
    )

    # Local AI recommended tone is Explanatory
    assert user_configs[user_id]["tone"] == "Explanatory"
    assert user_configs[user_id]["profile"] == "local_ai"
