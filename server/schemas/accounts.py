"""Pydantic request and response schemas for accounts and race history."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

LoginValue = Annotated[str, StringConstraints(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")]
PasswordValue = Annotated[str, StringConstraints(min_length=8, max_length=128)]


class RegisterRequest(BaseModel):
    """Validated credentials accepted by account creation."""
    login: LoginValue
    password: PasswordValue


class LoginRequest(BaseModel):
    """Credentials accepted by the login endpoint."""

    login: LoginValue
    password: PasswordValue


class AccountResponse(BaseModel):
    """Safe account fields returned to clients, excluding the password hash."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    login: str
    registered_at: datetime


class TokenResponse(BaseModel):
    """Bearer token payload returned after successful login."""
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class MatchHistoryItem(BaseModel):
    """Public view of one persisted completed match."""
    model_config = ConfigDict(from_attributes=True)

    id: str
    player_one_id: int
    player_two_id: int
    winner_id: int
    duration_seconds: float
    completed_at: datetime


class MatchHistoryResponse(BaseModel):
    """One page of match history with the pagination parameters applied."""

    matches: list[MatchHistoryItem]
    limit: int
    offset: int


class AccountStatsResponse(BaseModel):
    """Aggregate counts for matches, wins, and derived losses."""

    matches_played: int
    wins: int
    losses: int
