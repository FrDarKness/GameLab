from enum import Enum
import time
from typing import TYPE_CHECKING

from server.game.car_simulator import CarSimulator
from server.game.race_session import RaceSession
from shared.track_constants import (
    CAR_SPAWN_HEADING,
    CAR_SPAWN_X,
    CAR_SPAWN_Y,
    CAR_SPAWN_Z,
)

if TYPE_CHECKING:
    from fastapi import WebSocket


class RoomState(str, Enum):


    WAITING = "WAITING"
    READY = "READY"
    COUNTDOWN = "COUNTDOWN"
    RACING = "RACING"
    FINISHED = "FINISHED"


class Room:


    MAX_PLAYERS = 2

    def __init__(self, room_id: str) -> None:
        self.room_id = room_id
        self.state = RoomState.WAITING
        self.players: dict[str, WebSocket] = {}

        self.account_ids: dict[str, int] = {}

        self.cars: dict[str, CarSimulator] = {}
        self.car_tick_times: dict[str, float] = {}

        self.race_session = RaceSession()

    def add_player(self, player_id: str, websocket: "WebSocket", account_id: int) -> None:

        if len(self.players) >= self.MAX_PLAYERS:
            raise ValueError("Room is full")
        existing_ids = list(self.players)
        restarting_room = bool(
            existing_ids and self.race_session.phase.value != "WAITING"
        )

        if restarting_room:
            self.race_session = RaceSession()
            for existing_id in existing_ids:
                self.race_session.add_player(existing_id)

            for index, existing_id in enumerate(existing_ids):
                lane_y = CAR_SPAWN_Y if index == 0 else -CAR_SPAWN_Y
                self.cars[existing_id] = self._new_car(lane_y)
                self.car_tick_times[existing_id] = time.monotonic()
        self.players[player_id] = websocket
        self.account_ids[player_id] = account_id

        lane_y = CAR_SPAWN_Y if len(self.players) == 1 else -CAR_SPAWN_Y
        self.cars[player_id] = self._new_car(lane_y)
        self.car_tick_times[player_id] = time.monotonic()
        self.race_session.add_player(player_id)
        if len(self.players) == self.MAX_PLAYERS:
            self.state = RoomState.READY

    @staticmethod
    def _new_car(lane_y: float) -> CarSimulator:

        return CarSimulator(
            x=CAR_SPAWN_X,
            y=lane_y,
            z=CAR_SPAWN_Z,
            heading=CAR_SPAWN_HEADING,
            checkpoint_x=CAR_SPAWN_X,
            checkpoint_y=lane_y,
            checkpoint_heading=CAR_SPAWN_HEADING,
        )

    def remove_player(self, player_id: str) -> bool:

        if player_id not in self.players:
            return False
        self.race_session.disconnect(player_id)
        del self.players[player_id]
        self.account_ids.pop(player_id, None)
        self.cars.pop(player_id, None)
        self.car_tick_times.pop(player_id, None)
        if not self.players:
            return True
        self.state = (
            RoomState.FINISHED
            if self.race_session.phase.value == "FINISHED"
            else RoomState.WAITING
        )
        return False

    def start_race(self) -> bool:

        if self.state is not RoomState.COUNTDOWN:
            return False
        positions = {
            player_id: (car.x, car.y) for player_id, car in self.cars.items()
        }
        if not self.race_session.start(positions):
            return False
        self.state = RoomState.RACING
        return True

    def finish_race(self) -> bool:


        if (
            self.state is not RoomState.RACING
            or self.race_session.phase.value != "FINISHED"
        ):
            return False
        self.state = RoomState.FINISHED
        return True
