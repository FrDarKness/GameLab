"""Registration, login, account details, and authenticated match statistics."""

import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from server.database.models import MatchResult, UserAccount
from server.database.session import get_session
from server.schemas.accounts import (
    AccountResponse,
    AccountStatsResponse,
    LoginRequest,
    MatchHistoryItem,
    MatchHistoryResponse,
    RegisterRequest,
    TokenResponse,
)
from server.security.passwords import hash_password, verify_password
from server.security.tokens import InvalidTokenError, create_access_token, decode_access_token

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["accounts"])
_bearer = HTTPBearer(auto_error=False)
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


async def current_account(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    session: SessionDependency,
) -> UserAccount:
    """Resolve identity only from a signed bearer token, never a client user ID."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer token required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        user_id = decode_access_token(credentials.credentials)
    except InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    account = await session.get(UserAccount, user_id)
    if account is None:
        raise HTTPException(status_code=401, detail="Account not found")
    return account


CurrentAccount = Annotated[UserAccount, Depends(current_account)]


@router.post("/auth/register", response_model=AccountResponse, status_code=201)
async def register(payload: RegisterRequest, session: SessionDependency) -> UserAccount:
    """Hash the password off the event loop and create a unique account record."""
    account = UserAccount(
        login=payload.login.lower(),
        password_hash=await asyncio.to_thread(hash_password, payload.password),
    )
    session.add(account)
    try:
        await session.commit()
        await session.refresh(account)
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="Login is already registered") from exc
    except SQLAlchemyError as exc:
        await session.rollback()
        logger.exception("Database error while registering account")
        raise HTTPException(status_code=503, detail="Account service is temporarily unavailable") from exc
    return account


@router.post("/auth/login", response_model=TokenResponse)
async def login(payload: LoginRequest, session: SessionDependency) -> TokenResponse:
    """Verify credentials and issue a signed token without revealing which field failed."""
    account = await session.scalar(
        select(UserAccount).where(UserAccount.login == payload.login.lower())
    )
    password_matches = (
        await asyncio.to_thread(verify_password, payload.password, account.password_hash)
        if account is not None else False
    )
    if account is None or not password_matches:
        raise HTTPException(
            status_code=401,
            detail="Incorrect login or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        token, expires_in = create_access_token(account.id)
    except RuntimeError as exc:
        logger.exception("JWT signing configuration is invalid")
        raise HTTPException(status_code=503, detail="Authentication is not configured") from exc
    return TokenResponse(access_token=token, expires_in=expires_in)


@router.get("/account/me", response_model=AccountResponse)
async def account_info(account: CurrentAccount) -> UserAccount:
    """Return the account selected by the verified bearer token."""
    return account


@router.get("/account/stats", response_model=AccountStatsResponse)
async def account_stats(account: CurrentAccount, session: SessionDependency) -> AccountStatsResponse:
    """Count only persisted matches in which the authenticated account participated."""
    participated = or_(
        MatchResult.player_one_id == account.id,
        MatchResult.player_two_id == account.id,
    )
    matches_played = await session.scalar(
        select(func.count(MatchResult.id)).where(participated)
    ) or 0
    wins = await session.scalar(
        select(func.count(MatchResult.id)).where(
            participated, MatchResult.winner_id == account.id
        )
    ) or 0
    return AccountStatsResponse(
        matches_played=matches_played,
        wins=wins,
        losses=matches_played - wins,
    )


@router.get("/account/matches", response_model=MatchHistoryResponse)
async def account_matches(
    account: CurrentAccount,
    session: SessionDependency,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> MatchHistoryResponse:
    """Return the authenticated player's paginated match history."""
    matches = (await session.scalars(
        select(MatchResult)
        .where(or_(MatchResult.player_one_id == account.id, MatchResult.player_two_id == account.id))
        .order_by(MatchResult.completed_at.desc(), MatchResult.id.desc())
        .limit(limit)
        .offset(offset)
    )).all()
    return MatchHistoryResponse(
        matches=[MatchHistoryItem.model_validate(match) for match in matches],
        limit=limit,
        offset=offset,
    )
