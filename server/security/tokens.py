"""JWT issuance and validation for API and WebSocket authentication."""

from datetime import datetime, timedelta, timezone
import os

import jwt

_ALGORITHM = "HS256"


class InvalidTokenError(ValueError):
    """Raised when a bearer token cannot identify a valid account."""


def _signing_key() -> str:
    """Load the JWT secret lazily so import never accepts an unsafe default key."""
    key = os.getenv("JWT_SECRET_KEY", "")
    if len(key) < 32:
        raise RuntimeError("JWT_SECRET_KEY must contain at least 32 characters")
    return key


def create_access_token(user_id: int) -> tuple[str, int]:
    """Issue an expiring HS256 token whose subject is the database user ID."""
    minutes = int(os.getenv("JWT_EXPIRATION_MINUTES", "60"))
    if minutes < 1:
        raise RuntimeError("JWT_EXPIRATION_MINUTES must be positive")
    expires_in = minutes * 60
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {"sub": str(user_id), "iat": now, "exp": now + timedelta(seconds=expires_in)},
        _signing_key(),
        algorithm=_ALGORITHM,
    )
    return token, expires_in


def decode_access_token(token: str) -> int:
    """Verify signature and expiry, then return the numeric account subject."""
    try:
        payload = jwt.decode(token, _signing_key(), algorithms=[_ALGORITHM])
        subject = payload.get("sub")
        if not isinstance(subject, str) or not subject.isdigit():
            raise InvalidTokenError("Invalid token subject")
        return int(subject)
    except (jwt.PyJWTError, RuntimeError) as exc:
        raise InvalidTokenError("Invalid or expired access token") from exc
