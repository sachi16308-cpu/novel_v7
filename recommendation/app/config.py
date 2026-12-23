"""Environment configuration for the internal recommendation service."""
from __future__ import annotations

import os
from pathlib import Path


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


class Settings:
    host: str = os.getenv("RECOMMENDATION_HOST", "0.0.0.0")
    port: int = _int("RECOMMENDATION_PORT", 8100)
    internal_token: str = os.getenv("RECOMMENDATION_SERVICE_TOKEN", "").strip()

    db_type: str = os.getenv("DB_TYPE", "mysql").strip().lower()
    mysql_host: str = os.getenv("MYSQL_HOST", "db")
    mysql_port: int = _int("MYSQL_PORT", 3306)
    mysql_user: str = os.getenv("MYSQL_USER", "novelhub")
    mysql_password: str = os.getenv("MYSQL_PASSWORD", "")
    mysql_database: str = os.getenv("MYSQL_DATABASE", "novel_app_db")
    sqlite_path: str = os.getenv("SQLITE_PATH", "/data/novel_app.db")

    model_dir: Path = Path(os.getenv("MODEL_DIR", str(Path(__file__).resolve().parents[1] / "models")))
    epochs: int = _int("LIGHTFM_EPOCHS", 24)
    num_threads: int = _int("LIGHTFM_THREADS", 2)
    learning_rate: float = _float("LIGHTFM_LEARNING_RATE", 0.05)
    min_interactions: int = _int("LIGHTFM_MIN_INTERACTIONS", 1000)
    min_users: int = _int("LIGHTFM_MIN_USERS", 30)
    min_items: int = _int("LIGHTFM_MIN_ITEMS", 50)
    train_hour_utc: int = _int("RECOMMENDATION_TRAIN_HOUR_UTC", 3)
    max_interaction_rows: int = _int("LIGHTFM_MAX_ROWS", 500000)

    # Optional local Ollama taste-profile expansion. Disabled unless both the
    # flag and a model name are set; the service always works without it.
    ollama_enabled: bool = os.getenv("OLLAMA_ENABLED", "false").strip().lower() in {
        "1", "true", "yes", "on"
    }
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://ollama:11434").strip()
    ollama_model: str = os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b").strip()
    ollama_timeout_seconds: float = _float("OLLAMA_TIMEOUT_SECONDS", 2.5)
    ollama_background_timeout_seconds: float = _float(
        "OLLAMA_BACKGROUND_TIMEOUT_SECONDS", 25
    )
    ollama_cache_ttl_seconds: int = _int("OLLAMA_CACHE_TTL_SECONDS", 900)

    def ensure_dirs(self) -> None:
        self.model_dir.mkdir(parents=True, exist_ok=True)


settings = Settings()
settings.ensure_dirs()
