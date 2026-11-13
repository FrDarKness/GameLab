"""In-memory state for a single two-player game room."""

from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastapi import WebSocket


class RoomState(str, Enum):
    WAITING = "WAITING"
    READY = "READY"
    RACING = "RACING"
    FINISHED = "FINISHED"


class Room:
    """A room with a maximum of two connected players.

    Mutations are coordinated by ``RoomManager``'s lock.
    """

    MAX_PLAYERS = 2

    def __init__(self, room_id: str) -> None:
        self.room_id = room_id
        self.state = RoomState.WAITING
        self.players: dict[str, WebSocket] = {}

    def add_player(self, player_id: str, websocket: "WebSocket") -> None:
        if len(self.players) >= self.MAX_PLAYERS:
            raise ValueError("Room is full")
        self.players[player_id] = websocket
        if len(self.players) == self.MAX_PLAYERS:
            self.state = RoomState.READY

    def remove_player(self, player_id: str) -> bool:
        if player_id not in self.players:
            return False
        del self.players[player_id]
        if not self.players:
            return True
        self.state = RoomState.WAITING
        return False

    def start_race(self) -> bool:
        if self.state is not RoomState.READY:
            return False
        self.state = RoomState.RACING
        return True

    def finish_race(self) -> bool:
        if self.state is not RoomState.RACING:
            return False
        self.state = RoomState.FINISHED
        return True
