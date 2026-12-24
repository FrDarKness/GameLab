"""Server-owned checkpoint gates aligned to the colleague's imported track."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CheckpointGate:
    """A named track marker with a center and server-side detection radius."""

    name: str
    x: float
    y: float
    normal_x: float
    normal_y: float
    half_width: float


# Gate centers were checked against the road surface in the shipped Map.glb.
# Keeping each one on the asphalt avoids a valid driver waiting for an
# unreachable checkpoint before the server will count the lap.
START_GATE = CheckpointGate("start", 0.0, 0.0, -1.0, 0.0, 35.0)
TRACK_CHECKPOINTS = (
    CheckpointGate("southwest", -560.0, -330.0, 0.0, -1.0, 100.0),
    CheckpointGate("lower_track", -355.0, -1550.0, 0.0, -1.0, 100.0),
    CheckpointGate("east_slope", -35.0, -900.0, 0.57, 0.82, 100.0),
)
