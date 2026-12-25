

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

LoginValue = Annotated[str, StringConstraints(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")]
PasswordValue = Annotated[str, StringConstraints(min_length=8, max_length=128)]


class RegisterRequest(BaseModel):

    login: LoginValue
    password: PasswordValue


class LoginRequest(BaseModel):


    login: LoginValue
    password: PasswordValue


class AccountResponse(BaseModel):


    model_config = ConfigDict(from_attributes=True)

    id: int
    login: str
    registered_at: datetime


class TokenResponse(BaseModel):

    access_token: str
    token_type: str = "bearer"
    expires_in: int


class MatchHistoryItem(BaseModel):

    model_config = ConfigDict(from_attributes=True)

    id: str
    player_one_id: int
    player_two_id: int
    winner_id: int
    duration_seconds: float
    completed_at: datetime


class MatchHistoryResponse(BaseModel):


    matches: list[MatchHistoryItem]
    limit: int
    offset: int


class AccountStatsResponse(BaseModel):


    matches_played: int
    wins: int
    losses: int
