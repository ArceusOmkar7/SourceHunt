import pytest

from app.config import settings
from app.db import init_db


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    """Every test gets its own empty database and no live services (LLM, Exa, IAF)."""
    monkeypatch.setattr(settings, "db_path", tmp_path / "test.db")
    monkeypatch.setattr(settings, "use_agents", False)
    monkeypatch.setattr(settings, "exa_mcp_url", "")
    monkeypatch.setattr(settings, "iaf_api_url", "")
    monkeypatch.setattr(settings, "iaf_api_key", "")
    monkeypatch.setattr(settings, "iaf_browser_enabled", False)
    monkeypatch.setattr(settings, "nabl_live", False)
    monkeypatch.setattr(settings, "certipedia_enabled", False)
    monkeypatch.setattr(settings, "llm_provider", "ollama")
    init_db()
