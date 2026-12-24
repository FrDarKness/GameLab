# Keep the API image independent from Panda3D client dependencies.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install only the backend requirements so the runtime image stays small.
COPY server/requirements.txt /app/server/requirements.txt
RUN pip install --no-cache-dir -r /app/server/requirements.txt

# The server package imports modules by their repository package path.
COPY server /app/server
# Shared world-space constants keep client and server spawn heights identical.
COPY shared /app/shared

# Run the API as an unprivileged user inside the container.
RUN useradd --create-home --uid 10001 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

CMD ["uvicorn", "server.main:app", "--host", "0.0.0.0", "--port", "8000"]
