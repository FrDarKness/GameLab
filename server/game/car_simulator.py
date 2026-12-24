"""Small server-side counterpart to Character's driving equations."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from shared.track_constants import CAR_SPAWN_Z


@dataclass
class CarSimulator:
    """Integrate one car's authoritative state from validated player controls."""

    # Keep these tuning values aligned with Character; the server owns race motion.
    x: float = 0.0
    y: float = 0.0
    # Keep the car model's lowest wheel point level with the shared track surface.
    z: float = CAR_SPAWN_Z
    heading: float = 0.0
    speed: float = 0.0
    velocity_x: float = 0.0
    velocity_y: float = 0.0
    gear: int = 0
    engine_on: bool = False
    starter_jerk_timer: float = 0.0

    GEAR_SPECS = {
        -1: (-15.0, 0.8), 0: (0.0, 0.0), 1: (30.0, 1.5),
        2: (50.0, 1.3), 3: (60.0, 1.1), 4: (75.0, 0.9),
        5: (90.5, 0.7), 6: (100.0, 0.5),
    }

    def snapshot(self) -> dict[str, float]:
        """Return the authoritative pose to initialize both clients in a room."""
        return {
            "x": self.x,
            "y": self.y,
            "z": self.z,
            "heading": self.heading,
            "speed": self.speed,
        }

    def update(self, controls: dict[str, Any], dt: float) -> dict[str, float]:
        """Advance authoritative motion, clamping large frame gaps to limit jumps."""
        dt = min(max(dt, 0.0), 0.1)
        gear = controls.get("gear", self.gear)
        if isinstance(gear, int) and not isinstance(gear, bool) and gear in self.GEAR_SPECS:
            self.gear = gear
        self.engine_on = controls.get("engine_on", self.engine_on) is True
        if controls.get("starter_jerk") is True:
            self.starter_jerk_timer = 0.35

        forward = controls.get("forward") is True
        backward = controls.get("backward") is True
        left = controls.get("left") is True
        right = controls.get("right") is True
        handbrake = controls.get("handbrake") is True
        clutch = controls.get("clutch") is True
        gear_limit, accel_mult = self.GEAR_SPECS[self.gear]

        if not self.engine_on and self.starter_jerk_timer > 0:
            self.starter_jerk_timer = max(0.0, self.starter_jerk_timer - dt)
            if self.gear > 0:
                self.speed = min(1.5, self.speed + 12.0 * dt)
            elif self.gear < 0:
                self.speed = max(-1.5, self.speed - 12.0 * dt)
        if handbrake:
            self.speed = max(0.0, self.speed - 22.0 * dt) if self.speed > 0 else min(0.0, self.speed + 22.0 * dt)
        if self.engine_on and forward and self.gear != 0 and not clutch:
            if self.gear > 0:
                self.speed = min(gear_limit, self.speed + 5.0 * accel_mult * dt) if self.speed < gear_limit else max(gear_limit, self.speed - 9.0 * dt)
            elif self.speed > gear_limit:
                self.speed = max(gear_limit, self.speed - 5.0 * accel_mult * dt)
        elif backward:
            self.speed = max(0.0, self.speed - 6.5 * dt) if self.speed > 0 else min(0.0, self.speed + 6.5 * dt)
        elif self.starter_jerk_timer <= 0:
            self.speed = max(0.0, self.speed - 6.0 * dt) if self.speed > 0 else min(0.0, self.speed + 6.0 * dt)

        if abs(self.speed) > 0.2:
            turn = 60.0 * min(1.0, abs(self.speed) / 12.0) * (-1 if self.speed < 0 else 1)
            if handbrake:
                turn *= 1.25
            if left:
                self.heading += turn * dt
            if right:
                self.heading -= turn * dt

        radians = math.radians(self.heading)
        # Panda3D positive heading turns local +Y toward world -X.
        forward_x, forward_y = -math.sin(radians) * self.speed, math.cos(radians) * self.speed
        grip = max(2.0, 7.0 * (1.0 - (abs(self.speed) / 100.0 * 0.5)))
        if handbrake:
            grip *= 0.35
        self.velocity_x += (forward_x - self.velocity_x) * grip * dt
        self.velocity_y += (forward_y - self.velocity_y) * grip * dt
        self.x += self.velocity_x * dt
        self.y += self.velocity_y * dt
        return self.snapshot()
