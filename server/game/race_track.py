"""Server-owned checkpoint gates aligned to the colleague's imported track."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CheckpointGate:
    """A directed finite-width line that a car must cross in world coordinates."""

    name: str
    x: float
    y: float
    normal_x: float
    normal_y: float
    half_width: float


# The replacement GLB is one closed, narrow road loop. These world-space gates
# follow its start straight and three visible course sections; the server uses
# them in sequence so a player cannot claim laps by sending a lap message.
START_GATE = CheckpointGate("start", 0.0, 0.0, -1.0, 0.0, 35.0)
TRACK_CHECKPOINTS = (
    CheckpointGate("southwest", -575.0, -330.0, 0.0, -1.0, 55.0),
    CheckpointGate("north", -250.0, -1900.0, 1.0, 0.0, 55.0),
    CheckpointGate("east_slope", 100.0, -900.0, 0.57, 0.82, 65.0),
)
