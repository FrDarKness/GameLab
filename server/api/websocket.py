import asyncio
import logging
import time
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from server.game.room import RoomState
from server.game.room_manager import RoomFullError, RoomManager, RoomNotFoundError

logger = logging.getLogger(__name__)
router = APIRouter()
room_manager = RoomManager()


async def _send(websocket: WebSocket, message: dict[str, Any]) -> bool:
    try:
        await websocket.send_json(message)
        return True
    except (RuntimeError, OSError, WebSocketDisconnect):
        logger.info("Could not send WebSocket message; peer may have disconnected")
        return False


async def _broadcast(
    recipients: list[tuple[str, WebSocket]], message: dict[str, Any]
) -> None:
    await asyncio.gather(*(_send(websocket, message) for _, websocket in recipients))


async def _send_error(websocket: WebSocket, code: str, detail: str) -> None:
    await _send(websocket, {"type": "ERROR", "code": code, "detail": detail})


def _validated_controls(raw_controls: Any) -> dict[str, Any] | None:
    # Ignore client coordinates entirely; only bounded control flags reach simulation.
    fields = ("forward", "backward", "left", "right", "handbrake", "clutch", "engine_on", "starter_jerk")
    if not isinstance(raw_controls, dict) or any(
        field in raw_controls and not isinstance(raw_controls[field], bool) for field in fields
    ):
        return None
    gear = raw_controls.get("gear")
    if isinstance(gear, bool) or not isinstance(gear, int) or gear not in range(-1, 7):
        return None
    return {field: raw_controls.get(field, False) for field in fields} | {"gear": gear}


@router.websocket("/ws/rooms")
async def room_websocket(websocket: WebSocket) -> None:
    await websocket.accept()
    room_id: str | None = None
    player_id: str | None = None

    try:
        try:
            first_message = await websocket.receive_json()
        except (ValueError, WebSocketDisconnect):
            await _send_error(websocket, "INVALID_MESSAGE", "Expected CREATE or JOIN message")
            await websocket.close(code=1003)
            return

        if not isinstance(first_message, dict):
            await _send_error(websocket, "INVALID_MESSAGE", "Message must be a JSON object")
            await websocket.close(code=1003)
            return

        action = first_message.get("action")
        if action == "CREATE":
            room, player_id = await room_manager.create_room(websocket)
            room_id = room.room_id
            await _send(websocket, {
                "type": "ROOM_CREATED",
                "room_id": room_id,
                "player_id": player_id,
                "state": room.state.value,
            })
            logger.info("Room %s created by player %s", room_id, player_id)
        elif action == "JOIN":
            requested_id = first_message.get("room_id")
            if not isinstance(requested_id, str) or len(requested_id) != 5 or not requested_id.isdigit():
                await _send_error(websocket, "INVALID_ROOM_ID", "room_id must contain five digits")
                await websocket.close(code=1008)
                return
            try:
                room, player_id, recipients = await room_manager.join_room(requested_id, websocket)
            except RoomNotFoundError:
                await _send_error(websocket, "ROOM_NOT_FOUND", "Room does not exist")
                await websocket.close(code=1008)
                return
            except RoomFullError:
                await _send_error(websocket, "ROOM_FULL", "Room already has two players")
                await websocket.close(code=1008)
                return

            room_id = room.room_id
            await _send(websocket, {
                "type": "ROOM_JOINED",
                "room_id": room_id,
                "player_id": player_id,
                "other_player_ids": [
                    other_id for other_id, _ in recipients if other_id != player_id
                ],
                "state": room.state.value,
            })
            await _broadcast(recipients, {
                "type": "PLAYER_JOINED",
                "room_id": room_id,
                "player_id": player_id,
                "state": RoomState.READY.value,
            })
            logger.info("Player %s joined room %s", player_id, room_id)
        else:
            await _send_error(websocket, "INVALID_ACTION", "First action must be CREATE or JOIN")
            await websocket.close(code=1008)
            return

        await _receive_room_messages(websocket, room_id, player_id)
    except WebSocketDisconnect:
        logger.info("Player %s disconnected from room %s", player_id, room_id)
    except Exception:
        logger.exception("Unexpected WebSocket error in room %s", room_id)
        try:
            await _send_error(websocket, "INTERNAL_ERROR", "An internal server error occurred")
        except Exception:
            pass
    finally:
        if room_id is not None and player_id is not None:
            room, recipients = await room_manager.disconnect(room_id, player_id)
            if room is not None:
                await _broadcast(recipients, {
                    "type": "PLAYER_LEFT",
                    "room_id": room_id,
                    "player_id": player_id,
                    "state": room.state.value,
                })
            logger.info("Player %s removed from room %s", player_id, room_id)


async def _receive_room_messages(
    websocket: WebSocket, room_id: str, player_id: str
) -> None:
    while True:
        try:
            message = await websocket.receive_json()
        except ValueError:
            await _send_error(websocket, "INVALID_MESSAGE", "Message must be valid JSON")
            continue
        if not isinstance(message, dict):
            await _send_error(websocket, "INVALID_MESSAGE", "Message must be a JSON object")
            continue

        action = message.get("action")
        if action == "CAR_CONTROLS":
            controls = _validated_controls(message.get("controls"))
            if controls is None:
                await _send_error(
                    websocket,
                    "INVALID_CAR_CONTROLS",
                    "CAR_CONTROLS requires boolean controls and gear from -1 to 6",
                )
                continue
            room = await room_manager.get_room(room_id)
            if room is None or player_id not in room.cars:
                continue
            now = time.monotonic()
            dt = now - room.car_tick_times.get(player_id, now)
            room.car_tick_times[player_id] = now
            state = room.cars[player_id].update(controls, dt)
            # Broadcast authoritative snapshots to both the driver and opponent.
            await _broadcast(list(room.players.items()), {
                    "type": "CAR_STATE",
                    "player_id": player_id,
                    "state": state,
                })
        elif action == "START_RACE":
            changed, room, recipients = await room_manager.start_race(room_id)
            if not changed or room is None:
                await _send_error(websocket, "INVALID_STATE", "Race can start only when room is READY")
                continue
            await _broadcast(recipients, {"type": "RACE_STARTED", "state": room.state.value})
        elif action == "FINISH_RACE":
            changed, room, recipients = await room_manager.finish_race(room_id)
            if not changed or room is None:
                await _send_error(websocket, "INVALID_STATE", "Race can finish only when room is RACING")
                continue
            await _broadcast(recipients, {"type": "RACE_FINISHED", "state": room.state.value})
        else:
            await _send_error(websocket, "INVALID_ACTION", "Unknown room action")
