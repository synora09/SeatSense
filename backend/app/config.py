"""Application configuration loaded from environment variables."""

from functools import lru_cache
import os
import secrets
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings:
    """Central configuration for the SeatSense backend."""

    def __init__(self) -> None:
        default_db_path = (BACKEND_DIR / "seatsense.db").as_posix()
        self.database_url: str = os.getenv(
            "DATABASE_URL",
            f"sqlite:///{default_db_path}",
        )
        raw_origins = os.getenv(
            "CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173",
        )
        self.cors_origins: list[str] = [
            origin.strip() for origin in raw_origins.split(",") if origin.strip()
        ]
        self.seat_reconfirm_minutes: int = int(os.getenv("SEAT_RECONFIRM_MINUTES", "120"))
        self.expiry_check_interval_seconds: int = int(
            os.getenv("EXPIRY_CHECK_INTERVAL_SECONDS", "30")
        )
        self.seed_sample_data: bool = (
            os.getenv("SEED_SAMPLE_DATA", "true").strip().lower() in {"1", "true", "yes"}
        )
        default_layout_path = BACKEND_DIR / "layouts" / "sample_lrc_layout.json"
        raw_layout_path = os.getenv("LAYOUT_CONFIG_PATH", "").strip()
        if raw_layout_path:
            candidate = Path(raw_layout_path)
            self.layout_config_path: Path = (
                candidate if candidate.is_absolute() else (BACKEND_DIR / candidate)
            )
        else:
            self.layout_config_path = default_layout_path
        self.qr_base_url: str = os.getenv("QR_BASE_URL", "http://127.0.0.1:5173/scan").rstrip("/")
        # Ephemeral random fallback ensures no hardcoded static secret is shipped.
        self.auth_secret_key: str = os.getenv("AUTH_SECRET_KEY") or secrets.token_hex(32)
        self.auth_token_ttl_minutes: int = int(os.getenv("AUTH_TOKEN_TTL_MINUTES", "720"))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
