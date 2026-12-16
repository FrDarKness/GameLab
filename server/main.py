from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from server.api.accounts import router as accounts_router
from server.api.health import router as health_router
from server.api.websocket import router as websocket_router
from server.database.session import initialize_database

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize persistence on startup when configured, then yield to FastAPI."""
    # Local clients can start without a configured database; account routes return 503.
    await initialize_database()
    yield


app = FastAPI(title="GameLab API", version="0.1.0", lifespan=lifespan)
app.include_router(health_router)
app.include_router(accounts_router)
app.include_router(websocket_router)


@app.exception_handler(SQLAlchemyError)
async def database_error_handler(_request: Request, exc: SQLAlchemyError) -> JSONResponse:
    """Keep SQL details out of API responses while returning a retryable status."""
    logger.exception("Database operation failed", exc_info=exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "Database service is temporarily unavailable"},
    )
