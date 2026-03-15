import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv(override=True)


def _require(key: str) -> str:
    value = os.getenv(key)
    if not value:
        raise ValueError(f"Required environment variable '{key}' is not set.")
    return value


def _get(key: str, default: str) -> str:
    return os.getenv(key, default)


@dataclass
class Settings:
    # LLM
    llm_provider: str
    llm_model: str

    # API keys (only the one matching llm_provider is required at runtime)
    anthropic_api_key: str
    openai_api_key: str
    minimax_api_key: str

    # News
    newsapi_key: str

    # Email
    resend_api_key: str
    from_email: str

    # Database & storage
    database_path: str
    audio_dir: str

    # Pipeline tuning
    articles_per_topic: int
    min_age_score: int
    max_articles_in_brief: int
    tts_voice: str
    pipeline_hour: int
    pipeline_minute: int
    pipeline_max_workers: int

    # App
    secret_key: str


def load_settings() -> Settings:
    llm_provider = _get("LLM_PROVIDER", "anthropic")
    if llm_provider not in ("anthropic", "openai", "minimax"):
        raise ValueError(
            f"LLM_PROVIDER must be one of: anthropic, openai, minimax. Got: '{llm_provider}'"
        )

    # Only validate keys that are always required at startup.
    # LLM API keys are validated lazily in get_llm_provider() so that scripts
    # like init_db.py work without a fully configured environment.
    _require("NEWSAPI_KEY")
    _require("RESEND_API_KEY")

    return Settings(
        llm_provider=llm_provider,
        llm_model=_get("LLM_MODEL", "claude-sonnet-4-6"),
        anthropic_api_key=_get("ANTHROPIC_API_KEY", ""),
        openai_api_key=_get("OPENAI_API_KEY", ""),
        minimax_api_key=_get("MINIMAX_API_KEY", ""),
        newsapi_key=_require("NEWSAPI_KEY"),
        resend_api_key=_require("RESEND_API_KEY"),
        from_email=_get("FROM_EMAIL", "brief@kidsnews.app"),
        database_path=_get("DATABASE_PATH", "./kidsnews.db"),
        audio_dir=_get("AUDIO_DIR", "./audio"),
        articles_per_topic=int(_get("ARTICLES_PER_TOPIC", "15")),
        min_age_score=int(_get("MIN_AGE_SCORE", "3")),
        max_articles_in_brief=int(_get("MAX_ARTICLES_IN_BRIEF", "6")),
        tts_voice=_get("TTS_VOICE", "nova"),
        pipeline_hour=int(_get("PIPELINE_HOUR", "6")),
        pipeline_minute=int(_get("PIPELINE_MINUTE", "0")),
        pipeline_max_workers=int(_get("PIPELINE_MAX_WORKERS", "10")),
        secret_key=_get("SECRET_KEY", "change-me"),
    )


# Module-level singleton — loaded once on first import
settings = load_settings()
