from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Read values from backend/.env; ignore any extra lines in it
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str          # required: the app refuses to start without it
    llm_api_key: str = ""      # used from Phase 4
    llm_model: str = ""        # copy the exact model name from Google AI Studio
    app_env: str = "dev"       # "dev" on your laptop, "prod" on Render
    sim_speed: float = 3.0     # order simulator: 3 = three simulated minutes per real minute
    # Public hostnames allowed to reach /mcp, comma-separated, no https:// and no path.
    # Example on Render: twiggy-genie-u41t.onrender.com
    mcp_allowed_hosts: str = ""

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