from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


ENV_FILE_PATH = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    project_name: str = "Novel Reading and Writing Platform API"
    api_v1_prefix: str = "/api/v1"

    mongodb_uri: str = "mongodb+srv://username:password@cluster.mongodb.net/?retryWrites=true&w=majority"
    mongodb_uri_local: str = "mongodb://127.0.0.1:27017"
    mongodb_db_name: str = "novel_platform"

    jwt_secret_key: str = "change-me"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24

    cors_origins: str = "http://localhost:3000"

    rate_limit_requests: int = 120
    rate_limit_window_seconds: int = 60

    discovery_cache_ttl_seconds: int = 30

    upload_dir: str = "uploads"
    public_backend_base_url: str = "http://localhost:8000"

    admin_bootstrap_key: str = "change-this-admin-bootstrap-key"
    default_admin_username: str = "admin"
    default_admin_email: str = "admin@example.com"
    default_admin_password: str = "admin"

    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_email: str = ""
    smtp_from_name: str = "Novel Platform"
    smtp_use_tls: bool = True

    # Mailjet Configuration
    mailjet_api_key: str = ""
    mailjet_secret_key: str = ""
    mailjet_from_email: str = ""
    mailjet_from_name: str = "Bixbi"
    strict_email_delivery: bool = False

    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""

    geolocation_provider: str = "auto"
    geolocation_timeout_seconds: float = 1.5
    geolocation_retries: int = 1
    ipinfo_token: str = ""
    recommendation_cache_seconds: int = 900

    # Optional internal LightFM recommendation service (never public).
    recommendation_service_url: str = ""
    recommendation_service_token: str = ""
    recommendation_service_timeout_seconds: float = 1.2

    model_config = SettingsConfigDict(env_file=str(ENV_FILE_PATH), env_file_encoding="utf-8", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
