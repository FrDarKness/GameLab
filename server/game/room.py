from enum import Enum
import time
from typing import TYPE_CHECKING

from server.game.car_simulator import CarSimulator
from server.game.race_session import RaceSession
from shared.track_constants import CAR_SPAWN_Z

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
        # A waiting room may be reused after a pre-race disconnect aborted its session.
        if self.players and self.race_session.phase.value != "WAITING":
            self.race_session = RaceSession()
            for existing_id in self.players:
                self.race_session.add_player(existing_id)
        self.players[player_id] = websocket
        self.account_ids[player_id] = account_id
        # The imported track starts on its bottom straight near (0, 0), facing
        # toward negative X; stagger both cars across the road before the start gate.
        lane_y = -5.0 if len(self.players) == 1 else 5.0
        car = CarSimulator(x=15.0, y=lane_y, z=CAR_SPAWN_Z, heading=90.0)
        self.cars[player_id] = car
        self.car_tick_times[player_id] = time.monotonic()
        self.race_session.add_player(player_id)
        if len(self.players) == self.MAX_PLAYERS:
            self.state = RoomState.READY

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
