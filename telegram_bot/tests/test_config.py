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
