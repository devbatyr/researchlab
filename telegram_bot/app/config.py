from functools import lru_cache
from typing import Annotated, Optional, Set

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    # Telegram
    telegram_bot_token: str = Field(default="")
    telegram_allowed_user_ids: Annotated[Set[int], NoDecode] = Field(default_factory=set)

    # Backends
    gptr_ws_url: str = "ws://researchlab-gpt-researcher:8000/ws"
    gptr_http_url: str = "http://researchlab-gpt-researcher:8000"
    ollama_base_url: str = "http://192.168.1.20:11434"
    ollama_num_ctx: int = 32768
    prompt_context_share: float = 0.5
    chars_per_token: float = 3.0
    retriever: str = "tavily"
    tavily_api_key: Optional[str] = None
    fast_llm_model: str = "qwen3.5:9b"
    smart_llm_model: str = "gemma4:12b"
    strategic_llm_model: str = "gemma4:12b"
    ollama_embedding_model: str = "nomic-embed-text"

    # MP-41: claim judge (an experiment, off by default; plans/04 section 7)
    judge_enabled: bool = False
    judge_model: str = "gemma4:12b"
    judge_think: bool = False
    judge_timeout_s: float = 180.0

    # MP-30: the core writes a fact sheet before the report (the bot expects it when this is on)
    fact_sheet_enabled: bool = True

    # MP-31: ask a model for aspects when the topic text gives fewer than 2
    aspects_model_enabled: bool = True

    # Paths
    outputs_dir: str = "/app/outputs"
    my_docs_dir: str = "/app/my-docs"

    # Research runtime
    default_research_profile: str = "systems"
    max_concurrent_runs: int = 1
    run_idle_timeout_s: float = 1800.0
    run_total_timeout_s: float = 14400.0
    ws_max_size_mb: int = 50
    min_report_chars: int = 500
    report_language: str = "english"

    # UI & Telegram formatting
    status_edit_min_interval_s: float = 30.0
    preview_max_chars: int = 3500
    upload_max_mb: int = 20
    upload_allowed_ext: Annotated[Set[str], NoDecode] = Field(
        default_factory=lambda: {".pdf", ".md", ".txt", ".docx", ".csv"}
    )

    # Database (State storage for Stage 3)
    database_url: Optional[str] = None

    # Logging
    logging_level: str = "INFO"

    @field_validator("telegram_allowed_user_ids", mode="before")
    @classmethod
    def _parse_allowed_user_ids(cls, v):
        if isinstance(v, (int, float)):
            return {int(v)}
        if isinstance(v, str):
            raw = v.strip()
            if not raw:
                return set()
            return {int(x.strip()) for x in raw.split(",") if x.strip().isdigit()}
        if isinstance(v, (list, tuple, set)):
            return {int(x) for x in v if str(x).strip().isdigit()}
        return v

    @field_validator("upload_allowed_ext", mode="before")
    @classmethod
    def _parse_allowed_ext(cls, v):
        if isinstance(v, str):
            raw = v.strip()
            if not raw:
                return set()
            return {x.strip().lower() for x in raw.split(",") if x.strip()}
        if isinstance(v, (list, tuple, set)):
            return {str(x).strip().lower() for x in v if str(x).strip()}
        return v


@lru_cache()
def get_settings() -> Settings:
    return Settings()
