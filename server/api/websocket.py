import asyncio
import logging
import time
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from server.game.room import Room, RoomState
from server.database.profiles import get_public_profile
from server.game.room_manager import (
    RoomFullError,
    RoomManager,
    RoomNotFoundError,
    SameAccountError,
)
from server.database.results import persist_completed_race
from server.security.tokens import InvalidTokenError, decode_access_token

logger = logging.getLogger(__name__)
router = APIRouter()
room_manager = RoomManager()


async def _send(websocket: WebSocket, message: dict[str, Any]) -> bool:
    """Send one event and report a closed peer without aborting broadcasts."""
    try:
        await websocket.send_json(message)
        return True
    except (RuntimeError, OSError, WebSocketDisconnect):
        logger.info("Could not send WebSocket message; peer may have disconnected")
        return False


async def _broadcast(
    recipients: list[tuple[str, WebSocket]], message: dict[str, Any]
) -> None:
    """Send the same room event concurrently so one slow player cannot delay others."""
    await asyncio.gather(*(_send(websocket, message) for _, websocket in recipients))


async def _send_error(websocket: WebSocket, code: str, detail: str) -> None:
    await _send(websocket, {"type": "ERROR", "code": code, "detail": detail})


async def _run_race_countdown(room_id: str, room: Room) -> None:
    """Run the shared server countdown, cancelling implicitly if the room changes."""
    # The countdown clock belongs to the server and stops if either player leaves.
    for seconds in (2, 1):
        await asyncio.sleep(1.0)
        current = await room_manager.get_room(room_id)
        if current is not room or room.race_session.phase.value != "COUNTDOWN":
            return
        await _broadcast(list(room.players.items()), {
            "type": "COUNTDOWN", "seconds": seconds,
        })
    await asyncio.sleep(1.0)
    current = await room_manager.get_room(room_id)
    if current is not room or not room.start_race():
        return
    await _broadcast(list(room.players.items()), {
        "type": "RACE_STARTED",
        "state": room.state.value,
        "cars": [
            {"player_id": player_id, "state": car.snapshot()}
            for player_id, car in room.cars.items()
        ],
    })


def _validated_controls(raw_controls: Any) -> dict[str, Any] | None:
    """Allow only bounded control fields; client coordinates never enter simulation."""
    # Ignore client coordinates entirely; only bounded control flags reach simulation.
    fields = ("forward", "backward", "left", "right", "handbrake", "clutch", "engine_on", "starter_jerk", "off_track")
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
    """Authenticate a socket, join one room, relay events, and clean up on exit."""
    # Authenticate the handshake before accepting any room command or client ID.
    authorization = websocket.headers.get("authorization", "")
    scheme, separator, token = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer":
        await websocket.close(code=1008, reason="Bearer token required")
        return
    try:
        account_id = decode_access_token(token.strip())
    except InvalidTokenError:
        await websocket.close(code=1008, reason="Invalid or expired access token")
        return
    profile = await get_public_profile(account_id)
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
            room, player_id = await room_manager.create_room(websocket, account_id)
            room_id = room.room_id
            await _send(websocket, {
                "type": "ROOM_CREATED",
                "room_id": room_id,
                "player_id": player_id,
                "players": [{"player_id": player_id, **profile}],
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
                room, player_id, recipients = await room_manager.join_room(
                    requested_id, websocket, account_id
                )
            except RoomNotFoundError:
                await _send_error(websocket, "ROOM_NOT_FOUND", "Room does not exist")
                await websocket.close(code=1008)
                return
            except RoomFullError:
                await _send_error(websocket, "ROOM_FULL", "Room already has two players")
                await websocket.close(code=1008)
                return
            except SameAccountError:
                await _send_error(websocket, "DUPLICATE_ACCOUNT", "A player cannot join the same room twice")
                await websocket.close(code=1008)
                return

            room_id = room.room_id
            players = [
                {"player_id": room_player_id, **await get_public_profile(room_account_id)}
                for room_player_id, room_account_id in room.account_ids.items()
            ]
            joining_profile = next(
                item for item in players if item["player_id"] == player_id
            )
            await _send(websocket, {
                "type": "ROOM_JOINED",
                "room_id": room_id,
                "player_id": player_id,
                "players": players,
                "other_player_ids": [
                    other_id for other_id, _ in recipients if other_id != player_id
                ],
                "state": room.state.value,
            })
            await _broadcast(recipients, {
                "type": "PLAYER_JOINED",
                "room_id": room_id,
                "player_id": player_id,
                "profile": joining_profile,
                "state": RoomState.READY.value,
            })
            # Send both spawn poses immediately so neither car starts at the
            # remote model's placeholder position while waiting for race input.
            for room_player_id, car in room.cars.items():
                await _broadcast(recipients, {
                    "type": "CAR_STATE",
                    "player_id": room_player_id,
                    "state": car.snapshot(),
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
                result = room.race_session.result
                if result and result.get("reason") == "opponent_disconnected":
                    room.state = RoomState.FINISHED
                    # Preserve the survivor's public name for the result panel after
                    # Room.remove_player has removed the disconnected player's account.
                    result["players"] = [
                        {
                            "player_id": room_player_id,
                            **await get_public_profile(room_account_id),
                        }
                        for room_player_id, room_account_id in room.account_ids.items()
                    ]
                    await _broadcast(recipients, {
                        "type": "RACE_FINISHED", **result,
                    })
                elif result and result.get("reason") == "player_disconnected":
                    await _broadcast(recipients, {
                        "type": "RACE_ABORTED", **result,
                    })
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
    """Validate player actions and update authoritative room/race state."""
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
            if room.state is not RoomState.RACING:
                continue
            now = time.monotonic()
            dt = now - room.car_tick_times.get(player_id, now)
            room.car_tick_times[player_id] = now
            car = room.cars[player_id]
            state = car.update(controls, dt)
            collision_ids = [player_id]
            for other_id, other_car in room.cars.items():
                if other_id != player_id and car.resolve_collision(other_car):
                    collision_ids.append(other_id)
            # A collision changes both authoritative poses, so relay both together.
            for changed_id in collision_ids:
                await _broadcast(list(room.players.items()), {
                    "type": "CAR_STATE",
                    "player_id": changed_id,
                    "state": room.cars[changed_id].snapshot(),
                })
            if state.get("recovered") is True:
                # Recovery teleports must not sweep across and count race gates.
                room.race_session.rebase_position_after_teleport(
                    player_id, room.cars[player_id].x, room.cars[player_id].y
                )
                race_event = None
            elif room.cars[player_id].is_off_track:
                # Ignore checkpoint sweeps made while the car is reported off-road.
                # Rebasing each tick prevents the return to asphalt counting the
                # entire off-road movement as one giant gate crossing.
                room.race_session.rebase_position_after_teleport(
                    player_id, room.cars[player_id].x, room.cars[player_id].y
                )
                race_event = None
            else:
                race_event = room.race_session.update_position(
                    player_id, room.cars[player_id].x, room.cars[player_id].y
                )
            if race_event is not None:
                event_type = race_event.pop("type")
                car = room.cars[player_id]
                if event_type == "CHECKPOINT":
                    passed_name = race_event.get("checkpoint")
                    passed_gate = next(
                        (gate for gate in room.race_session.checkpoint_gates
                         if gate.name == passed_name),
                        None,
                    )
                    if passed_gate is not None:
                        # Recovery follows the last gate the server actually counted.
                        car.set_recovery_checkpoint(
                            passed_gate.x, passed_gate.y, car.heading
                        )
                elif event_type in {"LAP_STARTED", "LAP_COMPLETED"}:
                    start_gate = room.race_session.start_gate
                    car.set_recovery_checkpoint(
                        start_gate.x, start_gate.y, car.heading
                    )
                if event_type == "LAP_COMPLETED":
                    car.ability_used_this_lap = False
                if event_type == "RACE_FINISHED":
                    room.state = RoomState.FINISHED
                    if race_event.get("reason") == "completed":
                        account_order = list(room.players)
                        winner_account = room.account_ids.get(race_event.get("winner_id"))
                        try:
                            saved = await persist_completed_race(
                                result=race_event,
                                player_one_id=room.account_ids[account_order[0]],
                                player_two_id=room.account_ids[account_order[1]],
                                winner_id=winner_account,
                            )
                        except Exception:
                            logger.exception("Could not persist completed race %s", race_event.get("match_id"))
                            saved = False
                        race_event["result_saved"] = saved
                    # Send winner display names for normal finishes and disconnect wins.
                    race_event["players"] = [
                        {
                            "player_id": room_player_id,
                            **await get_public_profile(room_account_id),
                        }
                        for room_player_id, room_account_id in room.account_ids.items()
                    ]
                await _broadcast(list(room.players.items()), {
                    "type": event_type, "player_id": player_id, **race_event,
                })
        elif action == "RECOVER_CAR":
            room = await room_manager.get_room(room_id)
            if room is None or room.state is not RoomState.RACING:
                continue
            car = room.cars.get(player_id)
            # A recovery request is accepted only after the server has observed an
            # off-track control state; clients cannot use it as a free teleport.
            if car is None or not car.is_off_track:
                continue
            recovered_state = car.recover_to_checkpoint()
            # Keep the next race sweep anchored at the recovered location.
            room.race_session.rebase_position_after_teleport(
                player_id, car.x, car.y
            )
            await _broadcast(list(room.players.items()), {
                "type": "CAR_STATE",
                "player_id": player_id,
                "state": recovered_state,
            })
        elif action == "USE_ABILITY":
            ability = message.get("ability")
            if ability not in {"nitro", "coolant", "pitstop", "spikes", "oil", "jump"}:
                await _send_error(websocket, "INVALID_ABILITY", "Unknown ability")
                continue
            room = await room_manager.get_room(room_id)
            if room is None or room.state is not RoomState.RACING or player_id not in room.cars:
                await _send_error(websocket, "INVALID_STATE", "Abilities can only be used during a race")
                continue
            car = room.cars[player_id]
            ability_state = car.use_ability(ability)
            if ability_state is None:
                await _send_error(websocket, "ABILITY_UNAVAILABLE", "Ability was already used this lap")
                continue
            await _broadcast(list(room.players.items()), {
                "type": "ABILITY_USED", "player_id": player_id,
                "ability": ability, **ability_state,
            })
            await _broadcast(list(room.players.items()), {
                "type": "CAR_STATE", "player_id": player_id, "state": car.snapshot(),
            })
        elif action == "READY":
            room = await room_manager.get_room(room_id)
            if room is None:
                await _send_error(websocket, "INVALID_STATE", "Room no longer exists")
                continue
            all_ready = room.race_session.mark_ready(player_id)
            if all_ready is None:
                await _send_error(websocket, "INVALID_STATE", "Player is not eligible to ready")
                continue
            recipients = list(room.players.items())
            ready_count = len(room.race_session.ready_players)
            await _broadcast(recipients, {
                "type": "PLAYER_READY", "player_id": player_id,
                "ready_count": ready_count, "required": Room.MAX_PLAYERS,
            })
            if all_ready and room.race_session.begin_countdown():
                room.state = RoomState.COUNTDOWN
                await _broadcast(recipients, {"type": "COUNTDOWN", "seconds": 3})
                asyncio.create_task(_run_race_countdown(room_id, room))
        else:
            await _send_error(websocket, "INVALID_ACTION", "Unknown room action")
