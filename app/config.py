from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Server
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "info"

    # Auth (leave empty to disable)
    api_key: str = ""

    # CloakBrowser license & options
    cloakbrowser_license_key: str = ""
    headless: bool = True
    humanize: bool = False
    proxy_url: str = ""
    geoip: bool = False

    # Concurrency & lifecycle (tuned for 4C4G servers)
    max_concurrency: int = 2
    default_timeout_ms: int = 30000
    max_requests_per_browser: int = 200


settings = Settings()
