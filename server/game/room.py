from enum import Enum
import time
from typing import TYPE_CHECKING

from server.game.car_simulator import CarSimulator

if TYPE_CHECKING:
    from fastapi import WebSocket


class RoomState(str, Enum):
    WAITING = "WAITING"
    READY = "READY"
    RACING = "RACING"
    FINISHED = "FINISHED"


class Room:
    MAX_PLAYERS = 2

    def __init__(self, room_id: str) -> None:
        self.room_id = room_id
        self.state = RoomState.WAITING
        self.players: dict[str, WebSocket] = {}
        # Each room member has independent authoritative motion state and tick time.
        self.cars: dict[str, CarSimulator] = {}
        self.car_tick_times: dict[str, float] = {}

    def add_player(self, player_id: str, websocket: "WebSocket") -> None:
        if len(self.players) >= self.MAX_PLAYERS:
            raise ValueError("Room is full")
        self.players[player_id] = websocket
        car = CarSimulator(x=float(len(self.players) - 1) * 5.0)
        self.cars[player_id] = car
        self.car_tick_times[player_id] = time.monotonic()
        if len(self.players) == self.MAX_PLAYERS:
            self.state = RoomState.READY

    def remove_player(self, player_id: str) -> bool:
        if player_id not in self.players:
            return False
        del self.players[player_id]
        self.cars.pop(player_id, None)
        self.car_tick_times.pop(player_id, None)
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
