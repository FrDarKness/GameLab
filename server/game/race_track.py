"""Server-owned checkpoint gates aligned to the colleague's imported track."""

from dataclasses import dataclass
from shared.track_constants import RACE_START_CENTER, TRACK_ROUTE_CHECKPOINTS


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
START_GATE = CheckpointGate("start", *RACE_START_CENTER, -1.0, 0.0, 35.0)
TRACK_CHECKPOINTS = tuple(
    CheckpointGate(name, x, y, 0.0, 0.0, 100.0)
    for name, x, y in TRACK_ROUTE_CHECKPOINTS
)
