"""Server-owned checkpoint gates aligned to the colleague's imported track."""

from dataclasses import dataclass
from shared.track_constants import (
    RACE_START_CENTER,
    TRACK_CHECKPOINT_RADIUS,
    TRACK_ROUTE_CHECKPOINTS,
)


@dataclass(frozen=True)
class CheckpointGate:
    """A named track marker with a center and server-side detection radius."""

    name: str
    x: float
    y: float
    normal_x: float
    normal_y: float
    half_width: float


# Intermediate centers come from the transformed road mesh; the radius covers
# the whole sampled road width without making adjacent route sections overlap.
START_GATE = CheckpointGate("start", *RACE_START_CENTER, -1.0, 0.0, 35.0)
TRACK_CHECKPOINTS = tuple(
    CheckpointGate(name, x, y, 0.0, 0.0, TRACK_CHECKPOINT_RADIUS)
    for name, x, y in TRACK_ROUTE_CHECKPOINTS
)
