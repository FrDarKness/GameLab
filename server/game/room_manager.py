import asyncio
import secrets
from typing import TYPE_CHECKING
from uuid import uuid4

from server.game.room import Room

if TYPE_CHECKING:
    from fastapi import WebSocket


class RoomNotFoundError(LookupError):
    pass


class RoomFullError(ValueError):
    pass


class SameAccountError(ValueError):
    pass


class RoomManager:


    def __init__(self) -> None:
        self._rooms: dict[str, Room] = {}
        self._lock = asyncio.Lock()

    async def create_room(self, websocket: "WebSocket", account_id: int) -> tuple[Room, str]:

        async with self._lock:
            room_id = self._generate_room_id()
            while room_id in self._rooms:
                room_id = self._generate_room_id()

            room = Room(room_id)
            player_id = uuid4().hex
            room.add_player(player_id, websocket, account_id)
            self._rooms[room_id] = room
            return room, player_id

    async def join_room(
        self, room_id: str, websocket: "WebSocket", account_id: int
    ) -> tuple[Room, str, list[tuple[str, "WebSocket"]]]:

        async with self._lock:
            room = self._rooms.get(room_id)
            if room is None:
                raise RoomNotFoundError(room_id)
            if len(room.players) >= Room.MAX_PLAYERS:
                raise RoomFullError(room_id)
            if account_id in room.account_ids.values():
                raise SameAccountError(room_id)

            player_id = uuid4().hex
            room.add_player(player_id, websocket, account_id)
            recipients = list(room.players.items())
            return room, player_id, recipients

    async def disconnect(
        self, room_id: str, player_id: str
    ) -> tuple[Room | None, list[tuple[str, "WebSocket"]]]:

        async with self._lock:
            room = self._rooms.get(room_id)
            if room is None:
                return None, []
            if player_id not in room.players:
                return room, list(room.players.items())

            if not room.remove_player(player_id):
                return room, list(room.players.items())

            del self._rooms[room_id]
            return None, []

    async def get_room(self, room_id: str) -> Room | None:

        async with self._lock:
            return self._rooms.get(room_id)

    async def get_other_players(
        self, room_id: str, player_id: str
    ) -> list[tuple[str, "WebSocket"]]:

        async with self._lock:
            room = self._rooms.get(room_id)
            if room is None:
                return []
            return [
                (other_id, websocket)
                for other_id, websocket in room.players.items()
                if other_id != player_id
            ]

    async def start_race(
        self, room_id: str
    ) -> tuple[bool, Room | None, list[tuple[str, "WebSocket"]]]:

        async with self._lock:
            room = self._rooms.get(room_id)
            if room is None:
                return False, None, []
            changed = room.start_race()
            return changed, room, list(room.players.items())

    async def finish_race(
        self, room_id: str
    ) -> tuple[bool, Room | None, list[tuple[str, "WebSocket"]]]:

        async with self._lock:
            room = self._rooms.get(room_id)
            if room is None:
                return False, None, []
            changed = room.finish_race()
            return changed, room, list(room.players.items())

    @staticmethod
    def _generate_room_id() -> str:
        return f"{secrets.randbelow(90_000) + 10_000:05d}"
