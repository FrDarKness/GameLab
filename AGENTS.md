# Project instructions

This is a Python multiplayer racing game.

## Technologies
- Panda3D
- FastAPI
- WebSocket
- PostgreSQL
- SQLAlchemy
- Pydantic

## Architecture
- client: Panda3D game
- server: backend application
- shared: network protocols

## Rules
- Do not rewrite existing game mechanics unnecessarily.
- Preserve existing methods and class responsibilities.
- Keep client and server independent.
- Do not modify Panda3D objects from network threads.
- Use queues for communication between threads.
- Use type hints.
- Keep modules small and focused.
- Test each implementation stage.