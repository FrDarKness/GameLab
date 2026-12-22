# Run the GameLab server with Docker

Docker Compose starts the FastAPI server and PostgreSQL. Panda3D clients remain
separate processes and connect to the published server port.

## First run

1. Install and start Docker Engine (or Docker Desktop on Windows/macOS).
2. From the repository root, copy `.env.example` to `.env`.
3. Replace `POSTGRES_PASSWORD` with a unique alphanumeric password and set
   `JWT_SECRET_KEY` to a random secret of at least 32 characters. For example,
   generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
4. Build and start both services:

   ```sh
   docker compose up --build -d
   ```

The API waits for PostgreSQL's health check before starting. On startup it creates
the SQLAlchemy tables if they do not exist.

## Check the services

```sh
docker compose ps
docker compose logs -f server
curl http://127.0.0.1:8000/health
```

The health endpoint should return `{"status":"ok"}`. To stop the services while
keeping account and match data, run:

```sh
docker compose down
```

The database lives in the `postgres_data` Docker volume. `docker compose down -v`
also deletes that volume and its data.

## Connect a game client

The first game screen has a **SERVER WEBSOCKET URL** field. Enter the server
address there before logging in or registering. Use the Docker host's Tailscale
IP when connecting across separate networks, for example:

```text
ws://100.110.13.17:8000/ws/rooms
```

On the computer running Docker, `ws://127.0.0.1:8000/ws/rooms` also works. The
field is prefilled from `GAMELAB_WS_URL`, if set, or defaults to that local
address. The client derives the HTTP account API address from this field. The
host firewall must allow the selected `SERVER_PORT`.

When the game starts, players can log in or create an account on the first
screen. The client sends those credentials to the server's account API without
blocking the game loop, keeps the returned short-lived JWT in memory, and uses
it for the room WebSocket connection. Each player needs a separate account.

Do not commit `.env`; it contains database credentials and the JWT signing key.
Only `.env.example` belongs in version control.
