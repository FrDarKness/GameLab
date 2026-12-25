

from collections.abc import AsyncGenerator
import os
from threading import Lock

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from server.database.models import Base

_engine: AsyncEngine | None = None
_engine_url: str | None = None
_engine_lock = Lock()


def get_engine() -> AsyncEngine:

    global _engine, _engine_url
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not configured")
    with _engine_lock:
        if _engine is None or _engine_url != url:
            if _engine is not None:
                raise RuntimeError("DATABASE_URL changed while the application is running")
            _engine = create_async_engine(url, pool_pre_ping=True)
            _engine_url = url
        return _engine


async def initialize_database() -> None:

    if os.getenv("DATABASE_URL"):
        engine = get_engine()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)


async def get_session() -> AsyncGenerator[AsyncSession, None]:

    try:
        engine = get_engine()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="Database is not configured") from exc
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with session_factory() as session:
        yield session
