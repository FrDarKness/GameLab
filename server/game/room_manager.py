import asyncio
import secrets
from typing import TYPE_CHECKING
from uuid import uuid4

from server.game.room import Room

if TYPE_CHECKING:
    from fastapi import WebSocket


class RoomNotFoundError(LookupError):
    """Raised when a requested room code is not present in the live registry."""


class RoomFullError(ValueError):
    """Raised when a player tries to join a room that already has two members."""


class SameAccountError(ValueError):
    """Raised when one authenticated account attempts to occupy both seats."""


class RoomManager:
    """Serialize room membership changes and provide live rooms to handlers."""

    def __init__(self) -> None:
        self._rooms: dict[str, Room] = {}
        self._lock = asyncio.Lock()

    async def create_room(self, websocket: "WebSocket", account_id: int) -> tuple[Room, str]:
        """Create a unique room and attach its authenticated first player."""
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
        """Join an existing room, rejecting full rooms and duplicate accounts."""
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
        """Remove a member and return peers who need a disconnect notification."""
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
        """Return the current room snapshot under the registry lock."""
        async with self._lock:
            return self._rooms.get(room_id)

    async def get_other_players(
        self, room_id: str, player_id: str
    ) -> list[tuple[str, "WebSocket"]]:
        """Return current recipients excluding the player who sent the message."""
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
        """Attempt the room's guarded transition from countdown into racing."""
        async with self._lock:
            room = self._rooms.get(room_id)
            if room is None:
                return False, None, []
            changed = room.start_race()
            return changed, room, list(room.players.items())

    async def finish_race(
        self, room_id: str
    ) -> tuple[bool, Room | None, list[tuple[str, "WebSocket"]]]:
        """Apply a finish only when the room's RaceSession already has a result."""
        async with self._lock:
            room = self._rooms.get(room_id)
            if room is None:
                return False, None, []
            changed = room.finish_race()
            return changed, room, list(room.players.items())

    @staticmethod
    def _generate_room_id() -> str:
        return f"{secrets.randbelow(90_000) + 10_000:05d}"
