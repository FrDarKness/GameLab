from dataclasses import dataclass
import os


def _read_bool(name: str, default: bool = False) -> bool:
    """Parse common environment spellings without treating arbitrary text as true."""
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """Immutable process settings read from environment variables at import time."""

    host: str = os.getenv("SERVER_HOST", "127.0.0.1")
    port: int = int(os.getenv("SERVER_PORT", "8000"))
    reload: bool = _read_bool("SERVER_RELOAD")
    # Database credentials and JWT signing key are supplied only through the environment.
    database_url: str | None = os.getenv("DATABASE_URL")
    jwt_secret_key: str = os.getenv("JWT_SECRET_KEY", "")
    jwt_expiration_minutes: int = int(os.getenv("JWT_EXPIRATION_MINUTES", "60"))


settings = Settings()
