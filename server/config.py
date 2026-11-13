"""Environment based settings for the development server."""

from dataclasses import dataclass
import os


def _read_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    host: str = os.getenv("SERVER_HOST", "127.0.0.1")
    port: int = int(os.getenv("SERVER_PORT", "8000"))
    reload: bool = _read_bool("SERVER_RELOAD")


settings = Settings()
