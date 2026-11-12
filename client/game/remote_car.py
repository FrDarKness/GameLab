"""Visual representation of the other player's car."""

from pathlib import Path
import math
from typing import Any

from panda3d.core import NodePath, Vec3


class RemoteCar:
    """A non-physical car that smoothly follows networked state updates."""

    def __init__(self, game: Any, player_id: str, *, smoothing_rate: float = 10.0) -> None:
        self.game = game
        self.player_id = player_id
        self.smoothing_rate = smoothing_rate
        self.speed = 0.0
        self._target_position = Vec3(0, 0, 10)
        self._target_heading = 0.0
        self._target_speed = 0.0

        self.node: NodePath = game.render.attachNewNode(f"remote_car_{player_id[:8]}")
        model_path = Path(__file__).resolve().parents[2] / "models" / "car" / "source" / "Car.glb"
        self.visual: NodePath = game.loader.loadModel(str(model_path))
        if self.visual.isEmpty():
            self.node.removeNode()
            raise FileNotFoundError(f"Could not load remote car model: {model_path}")
        self.visual.reparentTo(self.node)
        self.visual.setP(90)
        self.visual.setH(180)
        self.node.setPos(self._target_position)

    def set_target_state(
        self, x: float, y: float, z: float, heading: float, speed: float
    ) -> None:
        self._target_position = Vec3(x, y, z)
        self._target_heading = heading
        self._target_speed = speed

    def update(self, dt: float) -> None:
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
        if not self.node.isEmpty():
            self.node.removeNode()
