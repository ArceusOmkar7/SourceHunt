from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    # Which language model to use: "ollama" (local) or "openai" (any OpenAI-compatible server).
    llm_provider: str = "ollama"
    openai_base_url: str = ""
    openai_api_key: str = ""
    openai_model: str = ""
    openai_timeout: int = 120

    ollama_model: str = "qwen3.5:4b"
    ollama_base_url: str = "http://localhost:11434"
    ollama_num_ctx: int = 8192
    ollama_reasoning: bool = False

    # Exa's public MCP server needs no API key. Empty disables web search (used by the tests).
    exa_mcp_url: str = "https://mcp.exa.ai/mcp"

    iaf_api_url: str = ""
    iaf_api_key: str = ""
    iaf_credits_per_month: int = 10
    iaf_credits_per_year: int = 30
    iaf_cache_days: int = 30
    # Local browser verification uses a separate persistent login, never a stored password.
    iaf_browser_enabled: bool = False
    iaf_browser_profile: Path = ROOT / ".local" / "iaf-browser"
    iaf_browser_cache_days: int = 7
    iaf_browser_monthly_limit: int = 10
    iaf_browser_yearly_limit: int = 30

    # NABL's public lab search and certificate check on nabl-india.org (no key needed).
    nabl_live: bool = True
    nabl_cache_days: int = 30

    # TÜV Rheinland Certipedia: public management-system certificate database (no key needed).
    certipedia_enabled: bool = True
    certipedia_cache_days: int = 7

    db_path: Path = ROOT / "data" / "suppliersearch.db"

    marketplace_leads: bool = True  # IndiaMART storefront names found by web search; nothing is read from it
    max_suppliers_per_run: int = 10
    adaptive_search_enabled: bool = True
    adaptive_min_suppliers: int = 3
    adaptive_max_queries: int = 4
    adaptive_max_pages: int = 8
    verify_top_k: int = 3
    page_cache_days: int = 7
    page_max_chars: int = 12000
    use_agents: bool = True
    agent_recursion_limit: int = 25


settings = Settings()
