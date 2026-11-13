"""Run the API with ``python -m server``."""

import uvicorn

from server.config import settings


if __name__ == "__main__":
    uvicorn.run(
        "server.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.reload,
    )
