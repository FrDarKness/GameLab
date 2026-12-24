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
    """Room lifecycle; COUNTDOWN and RACING transitions are server controlled."""

    WAITING = "WAITING"
    READY = "READY"
    COUNTDOWN = "COUNTDOWN"
    RACING = "RACING"
    FINISHED = "FINISHED"


class Room:
    """Own two WebSocket members and their server-side cars and race session."""

    MAX_PLAYERS = 2

    def __init__(self, room_id: str) -> None:
        self.room_id = room_id
        self.state = RoomState.WAITING
        self.players: dict[str, WebSocket] = {}
        # Map ephemeral room player IDs to identities verified from their JWT.
        self.account_ids: dict[str, int] = {}
        # Each room member has independent authoritative motion state and tick time.
        self.cars: dict[str, CarSimulator] = {}
        self.car_tick_times: dict[str, float] = {}
        # A room owns one authoritative race lifecycle shared by both players.
        self.race_session = RaceSession()

    def add_player(self, player_id: str, websocket: "WebSocket", account_id: int) -> None:
        """Add an authenticated member and place their car on a separate start lane."""
        if len(self.players) >= self.MAX_PLAYERS:
            raise ValueError("Room is full")
        existing_ids = list(self.players)
        restarting_room = bool(
            existing_ids and self.race_session.phase.value != "WAITING"
        )
        # A waiting room may be reused after a pre-race disconnect aborted its session.
        if restarting_room:
            self.race_session = RaceSession()
            for existing_id in existing_ids:
                self.race_session.add_player(existing_id)
            # A returning room gets fresh car state for its remaining player too.
            for index, existing_id in enumerate(existing_ids):
                lane_y = CAR_SPAWN_Y if index == 0 else -CAR_SPAWN_Y
                self.cars[existing_id] = self._new_car(lane_y)
                self.car_tick_times[existing_id] = time.monotonic()
        self.players[player_id] = websocket
        self.account_ids[player_id] = account_id
        # Keep online cars on the same opening straight as the solo spawn.
        lane_y = CAR_SPAWN_Y if len(self.players) == 1 else -CAR_SPAWN_Y
        self.cars[player_id] = self._new_car(lane_y)
        self.car_tick_times[player_id] = time.monotonic()
        self.race_session.add_player(player_id)
        if len(self.players) == self.MAX_PLAYERS:
            self.state = RoomState.READY

    @staticmethod
    def _new_car(lane_y: float) -> CarSimulator:
        """Create a clean authoritative car and its first recovery checkpoint."""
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
        """Remove a member and return True when the empty room can be deleted."""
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
        """Start only after countdown, seeding RaceSession from server car positions."""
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
        """Mark finished only after RaceSession has produced a validated result."""
        # A caller cannot declare a result; RaceSession must validate all three laps.
        if (
            self.state is not RoomState.RACING
            or self.race_session.phase.value != "FINISHED"
        ):
            return False
        self.state = RoomState.FINISHED
        return True
