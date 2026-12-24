from pathlib import Path
import math
import sys
from typing import Any

from panda3d.core import NodePath, Vec3


class RemoteCar:
    """Render one opponent and smooth its latest server snapshot on the game thread."""

    def __init__(self, game: Any, player_id: str, *, smoothing_rate: float = 10.0) -> None:
        self.game = game
        self.player_id = player_id
        self.smoothing_rate = smoothing_rate
        self.speed = 0.0
        self._target_position = Vec3(0, 0, 20)
        self._target_heading = 0.0
        self._target_speed = 0.0

        self.node: NodePath = game.render.attachNewNode(f"remote_car_{player_id[:8]}")
        try:
            self.visual: NodePath = game.loader.loadModel("models/car/source/Car.glb")
            if sys.platform == "win32":
                # Keep remote cars aligned with the Windows local-car correction.
                self.visual.setR(180)
        except OSError:
            self.node.removeNode()
        if self.visual.isEmpty():
            self.node.removeNode()
            raise FileNotFoundError(f"Could not load remote car model")
        self.visual.reparentTo(self.node)
        self.node.setPos(self._target_position)

    def set_target_state(
        self, x: float, y: float, z: float, heading: float, speed: float
    ) -> None:
        """Store a snapshot as interpolation targets; this method does no scene work."""
        self._target_position = Vec3(x, y, z)
        self._target_heading = heading
        self._target_speed = speed

    def update(self, dt: float) -> None:
        """Move the model toward its target with frame-rate independent easing."""
        if dt <= 0:
            return

        alpha = 1.0 - math.exp(-self.smoothing_rate * dt)
        current_position = self.node.getPos(self.game.render)
        self.node.setPos(
            self.game.render,
            current_position + (self._target_position - current_position) * alpha,
        )

        current_heading = self.node.getH(self.game.render)
        heading_delta = (self._target_heading - current_heading + 180.0) % 360.0 - 180.0
        self.node.setH(self.game.render, current_heading + heading_delta * alpha)
        self.speed += (self._target_speed - self.speed) * alpha

    def destroy(self) -> None:
        """Remove the Panda node when the opponent leaves or the room closes."""
        if not self.node.isEmpty():
            self.node.removeNode()
