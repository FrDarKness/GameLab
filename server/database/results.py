"""Persist only completed results emitted by the authoritative race session."""

import logging

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from server.database.models import MatchResult
from server.database.session import get_engine

logger = logging.getLogger(__name__)


async def persist_completed_match(
    session: AsyncSession,
    *,
    match_id: str,
    player_one_id: int,
    player_two_id: int,
    winner_id: int,
    duration_seconds: float,
) -> bool:
    """Store a validated result once; repeated delivery is idempotent."""
    if player_one_id == player_two_id or winner_id not in {player_one_id, player_two_id}:
        raise ValueError("Match participants and winner are invalid")
    if duration_seconds < 0:
        raise ValueError("Match duration cannot be negative")
    if await session.get(MatchResult, match_id) is not None:
        return False
    session.add(MatchResult(
        id=match_id,
        player_one_id=player_one_id,
        player_two_id=player_two_id,
        winner_id=winner_id,
        duration_seconds=duration_seconds,
    ))
    try:
        await session.commit()
    except IntegrityError:
        # A concurrent duplicate insert means another handler already saved it.
        await session.rollback()
        return False
    except SQLAlchemyError:
        await session.rollback()
        logger.exception("Could not save completed race result %s", match_id)
        raise
    return True


async def persist_completed_race(
    *,
    result: dict[str, object],
    player_one_id: int,
    player_two_id: int,
    winner_id: int,
    session: AsyncSession | None = None,
) -> bool:
    """Persist only a server-produced finish and optionally reuse a caller's session."""
    if result.get("reason") != "completed" or result.get("phase") != "FINISHED":
        return False
    match_id = result.get("match_id")
    duration = result.get("duration_seconds")
    if not isinstance(match_id, str) or not isinstance(duration, (int, float)):
        raise ValueError("Race result is missing its server-generated match ID or duration")
    if session is not None:
        return await persist_completed_match(
            session,
            match_id=match_id,
            player_one_id=player_one_id,
            player_two_id=player_two_id,
            winner_id=winner_id,
            duration_seconds=float(duration),
        )
    factory = async_sessionmaker(bind=get_engine(), expire_on_commit=False)
    async with factory() as session:
        return await persist_completed_match(
            session,
            match_id=match_id,
            player_one_id=player_one_id,
            player_two_id=player_two_id,
            winner_id=winner_id,
            duration_seconds=float(duration),
        )
