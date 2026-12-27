import os

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Read values from backend/.env; ignore any extra lines in it
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str          # required: the app refuses to start without it
    app_env: str = "dev"       # "dev" on your laptop, "prod" on Render
    sim_speed: float = 3.0     # order simulator: 3 = three simulated minutes per real minute
    # Public hostnames allowed to reach /mcp, comma-separated, no https:// and no path.
    # Example on Render: twiggy-genie-u41t.onrender.com
    mcp_allowed_hosts: str = ""

    # --- LLMs (Phase 4). Gemini is tried first, Groq is the backup. ---
    gemini_api_key: str = ""
    gemini_model: str = ""                       # copy the exact name from Google AI Studio
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    llm_timeout_seconds: float = 30.0

    # How Genie reaches its own /mcp. Empty = this same server on 127.0.0.1.
    self_base_url: str = ""

    @property
    def own_base_url(self) -> str:
        # Render (and most hosts) tell the app its port in the PORT variable.
        return self.self_base_url or f"http://127.0.0.1:{os.environ.get('PORT', '8000')}"

    @property
    def sqlalchemy_url(self) -> str:
        """Neon gives 'postgresql://...'. SQLAlchemy needs to be told
        to use the psycopg driver, so we change the prefix."""
        url = self.database_url
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://"):]
        if url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://"):]
        return url


settings = Settings()