"""
Set up minimum required environment variables before any test module is
imported. This runs at conftest-import time (before collection), so the
module-level `settings = load_settings()` in config.py succeeds without
real API keys.
"""
import os

import pytest

os.environ.setdefault("LLM_PROVIDER", "anthropic")
os.environ.setdefault("ANTHROPIC_API_KEY", "sk-ant-test")
os.environ.setdefault("NEWSAPI_KEY", "newsapi-test")
os.environ.setdefault("RESEND_API_KEY", "re_test")


@pytest.fixture
def tmp_db(tmp_path):
    """Temporary SQLite DB initialised with schema + topics. Auto-cleaned up."""
    from kidsnews.database.db import init_db
    db_path = str(tmp_path / "test.db")
    init_db(db_path)
    return db_path
