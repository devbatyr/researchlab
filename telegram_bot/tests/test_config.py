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
from app.bot.handlers.config import cb_set_profile, cb_set_tone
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
async def test_p21_cb_set_tone_marks_manual():
    """P21: Setting tone flags tone_manually_set=True."""
    settings = Settings(telegram_bot_token="test")
    user_configs = {100: {"tone": "Objective", "query": "Test query"}}
    user_id = 100

    callback = MagicMock()
    callback.from_user.id = user_id
    callback.data = "set_tone_Critical"
    callback.message.edit_text = AsyncMock()
    callback.answer = AsyncMock()

    await cb_set_tone(callback=callback, settings=settings, user_configs=user_configs, store=None)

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


@pytest.mark.asyncio
async def test_cb_set_mode_and_source():
    from app.bot.handlers.config import cb_set_mode, cb_set_source
    settings = Settings(telegram_bot_token="test")
    user_configs = {100: {"query": "Test", "report_type": "detailed_report", "report_source": "web"}}
    user_id = 100

    callback = MagicMock()
    callback.from_user.id = user_id
    callback.data = "set_mode_research_report"
    callback.message.edit_text = AsyncMock()
    callback.answer = AsyncMock()

    await cb_set_mode(callback=callback, settings=settings, user_configs=user_configs, store=None)
    assert user_configs[user_id]["report_type"] == "research_report"

    callback.data = "set_source_my_docs"
    await cb_set_source(callback=callback, settings=settings, user_configs=user_configs, store=None)
    assert user_configs[user_id]["report_source"] == "my_docs"


@pytest.mark.asyncio
async def test_cb_reformulate_query():
    from app.bot.handlers.config import cb_reformulate_query
    user_configs = {100: {"query": "Старый плохой запрос"}}
    callback = MagicMock()
    callback.from_user.id = 100
    callback.message.edit_text = AsyncMock()
    callback.answer = AsyncMock()
    state = AsyncMock()

    await cb_reformulate_query(callback=callback, state=state, user_configs=user_configs)
    assert user_configs[100]["query"] == ""
    state.clear.assert_awaited_once()


@pytest.mark.asyncio
async def test_build_config_text_with_warnings_and_hints():
    from app.bot.handlers.config import build_config_text
    from app.domain.profiles import get_profile

    # Canonical query in English - no warning
    profile = get_profile("systems")
    cfg = {"query": "Architecture of DPDK rte_ring", "report_type": "detailed_report", "tone": "Analytical"}
    text, has_warn = await build_config_text(cfg, profile, store=None)
    assert has_warn is False
    assert "Внимание" not in text
    assert "Подсказка тона" in text
    assert "Оценка времени:</b> ~2 ч" in text

    # Query with Cyrillic - should have language warning (E1)
    cfg_ru = {"query": "Архитектура DPDK rte_ring", "report_type": "detailed_report", "tone": "Analytical"}
    text_ru, has_warn_ru = await build_config_text(cfg_ru, profile, store=None)
    assert has_warn_ru is True
    assert "Язык темы" in text_ru

    # System design query - should have warning
    cfg_sd = {"query": "Design system architecture and topology of services", "report_type": "research_report", "tone": "Objective"}
    text_sd, has_warn_sd = await build_config_text(cfg_sd, profile, store=None)
    assert has_warn_sd is True
    assert "топология, слои" in text_sd


@pytest.mark.asyncio
async def test_cb_set_source_hybrid_is_kept_and_shown_in_the_keyboard():
    from app.bot.handlers.config import cb_set_source
    from app.bot.keyboards import get_config_keyboard, REPORT_SOURCE_LABELS
    from app.domain.profiles import get_profile

    settings = MagicMock()
    settings.default_research_profile = "systems"
    user_id = 101
    user_configs = {user_id: {"report_source": "web"}}
    callback = MagicMock()
    callback.from_user.id = user_id
    callback.data = "set_source_hybrid"
    callback.message.edit_text = AsyncMock()
    callback.answer = AsyncMock()
    await cb_set_source(callback=callback, settings=settings, user_configs=user_configs, store=None)
    assert user_configs[user_id]["report_source"] == "hybrid"
    profile = get_profile("systems")
    kb = get_config_keyboard(user_configs[user_id], profile, False)
    texts = [b.text for row in kb.inline_keyboard for b in row]
    assert any(t.startswith("📁+🌐 Документы и интернет") and t.endswith("✓") for t in texts)
    assert REPORT_SOURCE_LABELS["hybrid"] == "📁+🌐 Документы и интернет"
