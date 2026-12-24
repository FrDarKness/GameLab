"""Authoritative two-player race readiness, lap tracking, and results."""

from __future__ import annotations

import time
from enum import Enum
from typing import Any
import uuid

from server.game.race_track import CheckpointGate, START_GATE, TRACK_CHECKPOINTS


class RacePhase(str, Enum):
    """Server-owned lifecycle states; only RACING positions can advance laps."""

    WAITING = "WAITING"
    COUNTDOWN = "COUNTDOWN"
    RACING = "RACING"
    FINISHED = "FINISHED"
    ABORTED = "ABORTED"


class RaceSession:
    """Track readiness, ordered checkpoints, laps, disconnects, and one race result."""

    LAPS_TO_FINISH = 3

    def __init__(
        self,
        checkpoint_gates: tuple[CheckpointGate, ...] = TRACK_CHECKPOINTS,
        start_gate: CheckpointGate = START_GATE,
    ) -> None:
        self.phase = RacePhase.WAITING
        self.checkpoint_gates = checkpoint_gates
        self.start_gate = start_gate
        self.players: set[str] = set()
        self.ready_players: set[str] = set()
        self.laps: dict[str, int] = {}
        self._checkpoint_index: dict[str, int] = {}
        self._has_started_lap: set[str] = set()
        self._last_positions: dict[str, tuple[float, float]] = {}
        self.started_at: float | None = None
        self.finished_at: float | None = None
        self.result: dict[str, Any] | None = None
        self.match_id = str(uuid.uuid4())

    def add_player(self, player_id: str) -> None:
        """Register a room member before countdown and initialize their progress."""
        if self.phase is not RacePhase.WAITING:
            raise RuntimeError("Players can join only before the race starts")
        self.players.add(player_id)
        self.laps[player_id] = 0
        self._checkpoint_index[player_id] = 0

    def mark_ready(self, player_id: str) -> bool | None:
        """Mark an eligible player ready; return whether both players are ready."""
        if self.phase is not RacePhase.WAITING or player_id not in self.players:
            return None
        self.ready_players.add(player_id)
        return len(self.players) == 2 and self.ready_players == self.players

    def begin_countdown(self) -> bool:
        """Enter countdown only when exactly two registered players are ready."""
        if self.phase is not RacePhase.WAITING or len(self.players) != 2 or self.ready_players != self.players:
            return False
        self.phase = RacePhase.COUNTDOWN
        return True

    def start(self, initial_positions: dict[str, tuple[float, float]]) -> bool:
        """Start timing and seed previous positions for reliable gate sweeps."""
        if self.phase is not RacePhase.COUNTDOWN or not self.players.issubset(initial_positions):
            return False
        self._last_positions = {key: initial_positions[key] for key in self.players}
        self.started_at = time.monotonic()
        self.phase = RacePhase.RACING
        return True

    def rebase_position_after_teleport(self, player_id: str, x: float, y: float) -> None:
        """Move the sweep origin after recovery without counting the teleport as driving."""
        if self.phase is RacePhase.RACING and player_id in self.players:
            self._last_positions[player_id] = (float(x), float(y))

    def update_position(self, player_id: str, x: float, y: float) -> dict[str, Any] | None:
        """Advance one player's ordered route progress from server-simulated coordinates."""
        if self.phase is not RacePhase.RACING or player_id not in self.players:
            return None
        current = (float(x), float(y))
        previous = self._last_positions.get(player_id)
        self._last_positions[player_id] = current
        if previous is None:
            return None

        # Record the launch across the start line before accepting route gates.
        if player_id not in self._has_started_lap and self._crossed_forward(
            previous, current, self.start_gate
        ):
            self._has_started_lap.add(player_id)
            return {"type": "LAP_STARTED", "player_id": player_id,
                    "lap": 0, "next_checkpoint": self._next_checkpoint(player_id)}

        checkpoint_index = self._checkpoint_index[player_id]
        if checkpoint_index < len(self.checkpoint_gates):
            gate = self.checkpoint_gates[checkpoint_index]
            # Checkpoints are ordered road zones, not narrow directional gates.
            # This tolerates steering drift and small coordinate differences while
            # still requiring the server-simulated car to visit each point in order.
            if self._segment_reaches_checkpoint(previous, current, gate):
                self._checkpoint_index[player_id] += 1
                return {"type": "CHECKPOINT", "checkpoint": gate.name,
                        "lap": self.laps[player_id], "next_checkpoint": self._next_checkpoint(player_id)}
            return None

        if self._crossed_forward(previous, current, self.start_gate):
            self.laps[player_id] += 1
            self._checkpoint_index[player_id] = 0
            if self.laps[player_id] >= self.LAPS_TO_FINISH:
                self._finish(player_id, "completed")
                return {"type": "RACE_FINISHED", **self.result}
            return {"type": "LAP_COMPLETED", "player_id": player_id,
                    "lap": self.laps[player_id], "total_laps": self.LAPS_TO_FINISH,
                    "next_checkpoint": self._next_checkpoint(player_id)}
        return None

    def disconnect(self, player_id: str) -> dict[str, Any] | None:
        """Abort before racing or award the race to the connected opponent."""
        if player_id not in self.players:
            return self.result
        self.players.remove(player_id)
        if self.phase is RacePhase.FINISHED:
            return self.result
        opponent = next(iter(self.players), None)
        if self.phase is RacePhase.RACING and opponent is not None:
            self._finish(opponent, "opponent_disconnected")
        else:
            self.phase = RacePhase.ABORTED
            self.finished_at = time.monotonic()
            self.result = self._result(None, "player_disconnected")
        return self.result

    def progress(self, player_id: str) -> dict[str, Any]:
        """Build the public progress snapshot without exposing mutable session maps."""
        return {
            "player_id": player_id,
            "lap": self.laps.get(player_id, 0),
            "total_laps": self.LAPS_TO_FINISH,
            "next_checkpoint": self._next_checkpoint(player_id),
            "ready": player_id in self.ready_players,
        }

    def _next_checkpoint(self, player_id: str) -> str:
        index = self._checkpoint_index.get(player_id, 0)
        return self.checkpoint_gates[index].name if index < len(self.checkpoint_gates) else self.start_gate.name

    @staticmethod
    def _crossed_forward(
        previous: tuple[float, float], current: tuple[float, float], gate: CheckpointGate
    ) -> bool:
        """Check a swept segment crosses the gate forward and within its half-width."""
        # Check the swept segment, so fast cars cannot skip a narrow gate between ticks.
        prev_distance = (previous[0] - gate.x) * gate.normal_x + (previous[1] - gate.y) * gate.normal_y
        curr_distance = (current[0] - gate.x) * gate.normal_x + (current[1] - gate.y) * gate.normal_y
        if not (prev_distance <= 0.0 < curr_distance):
            return False
        ratio = -prev_distance / (curr_distance - prev_distance)
        crossing_x = previous[0] + (current[0] - previous[0]) * ratio
        crossing_y = previous[1] + (current[1] - previous[1]) * ratio
        lateral = -(crossing_x - gate.x) * gate.normal_y + (crossing_y - gate.y) * gate.normal_x
        return abs(lateral) <= gate.half_width

    @staticmethod
    def _segment_reaches_checkpoint(
        previous: tuple[float, float], current: tuple[float, float], gate: CheckpointGate
    ) -> bool:
        """Return true when a server-tick movement segment enters a checkpoint zone."""
        segment_x = current[0] - previous[0]
        segment_y = current[1] - previous[1]
        segment_length_sq = segment_x * segment_x + segment_y * segment_y
        if segment_length_sq <= 1e-9:
            closest_x, closest_y = previous
        else:
            progress = (
                (gate.x - previous[0]) * segment_x
                + (gate.y - previous[1]) * segment_y
            ) / segment_length_sq
            progress = max(0.0, min(1.0, progress))
            closest_x = previous[0] + segment_x * progress
            closest_y = previous[1] + segment_y * progress
        distance_sq = (closest_x - gate.x) ** 2 + (closest_y - gate.y) ** 2
        return distance_sq <= gate.half_width ** 2

    def _finish(self, winner_id: str, reason: str) -> None:
        self.phase = RacePhase.FINISHED
        self.finished_at = time.monotonic()
        self.result = self._result(winner_id, reason)

    def _result(self, winner_id: str | None, reason: str) -> dict[str, Any]:
        duration = None
        if self.started_at is not None and self.finished_at is not None:
            duration = max(0.0, self.finished_at - self.started_at)
        return {
            "match_id": self.match_id,
            "winner_id": winner_id,
            "reason": reason,
            "laps": dict(self.laps),
            "duration_seconds": duration,
            "phase": self.phase.value,
        }
