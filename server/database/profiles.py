"""Read the small public profile displayed in a multiplayer room."""

import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from server.database.models import MatchResult, UserAccount
from server.database.session import get_engine

logger = logging.getLogger(__name__)


async def get_public_profile(account_id: int) -> dict[str, str | int | None]:
    """Return a player's nickname and completed wins for the in-game scoreboard."""
    try:
        factory = async_sessionmaker(bind=get_engine(), expire_on_commit=False)
        async with factory() as session:
            row = await session.execute(
                select(UserAccount.login, func.count(MatchResult.id))
                .outerjoin(MatchResult, MatchResult.winner_id == UserAccount.id)
                .where(UserAccount.id == account_id)
                .group_by(UserAccount.id, UserAccount.login)
            )
            profile = row.one_or_none()
            if profile is not None:
                return {"login": profile[0], "wins": int(profile[1])}
    except Exception:
        # A profile lookup must not disconnect players from a room if the DB is down.
        logger.exception("Could not load scoreboard profile for account %s", account_id)
    return {"login": "Player", "wins": None}
