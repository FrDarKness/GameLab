"""Small server-side counterpart to Character's driving equations."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from shared.track_constants import (
    CAR_SPAWN_Z,
    ENGINE_COOLING_OFF_RATE,
    ENGINE_COOLING_ON_RATE,
    ENGINE_HEAT_BASE_RATE,
    ENGINE_HEAT_SPEED_RATE,
    ENGINE_NITRO_HEAT_RATE,
    OFF_TRACK_FRICTION,
)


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
    is_off_track: bool = False
    off_track_timer: float = 0.0
    overheat_level: float = 0.0
    is_overheated: bool = False
    coolant_timer: float = 0.0
    nitro_timer: float = 0.0
    spikes_timer: float = 0.0
    jump_offset: float = 0.0
    jump_velocity: float = 0.0
    ability_used_this_lap: bool = False
    checkpoint_x: float = 0.0
    checkpoint_y: float = 0.0
    checkpoint_heading: float = 0.0
    just_recovered: bool = False

    GEAR_SPECS = {
        -1: (-15.0, 0.8), 0: (0.0, 0.0), 1: (30.0, 1.5),
        2: (50.0, 1.3), 3: (70.0, 1.1), 4: (90.0, 0.9),
        5: (120.5, 0.7), 6: (140.0, 0.4),
    }

    def snapshot(self) -> dict[str, Any]:
        """Return the authoritative pose to initialize both clients in a room."""
        return {
            "x": self.x,
            "y": self.y,
            "z": self.z,
            "heading": self.heading,
            "speed": self.speed,
            "engine_on": self.engine_on,
            "is_off_track": self.is_off_track,
            "off_track_timer": self.off_track_timer,
            "overheat_level": self.overheat_level,
            "is_overheated": self.is_overheated,
            "nitro_timer": self.nitro_timer,
            "spikes_timer": self.spikes_timer,
            "recovered": self.just_recovered,
        }

    def update(self, controls: dict[str, Any], dt: float) -> dict[str, Any]:
        """Advance authoritative motion, clamping large frame gaps to limit jumps."""
        dt = min(max(dt, 0.0), 0.1)
        self.just_recovered = False
        gear = controls.get("gear", self.gear)
        if isinstance(gear, int) and not isinstance(gear, bool) and gear in self.GEAR_SPECS:
            self.gear = gear
        was_off_track = self.is_off_track
        self.is_off_track = controls.get("off_track", False) is True
        if self.is_off_track:
            # The server enforces the same engine lock as the local Character.
            self.engine_on = False
            self.starter_jerk_timer = 0.0
        else:
            self.engine_on = controls.get("engine_on", self.engine_on) is True
        if self.is_off_track:
            self.off_track_timer += dt
            # Cut the engine once on the transition, then let the driver restart.
            if not was_off_track:
                self.engine_on = False
            if self.off_track_timer >= 5.0:
                self.recover_to_checkpoint()
        else:
            self.off_track_timer = 0.0
        if self.is_overheated and self.overheat_level > 30.0:
            self.engine_on = False
        if self.coolant_timer > 0.0:
            self.coolant_timer = max(0.0, self.coolant_timer - dt)
            self.overheat_level = 0.0
            self.is_overheated = False
        elif (self.engine_on and controls.get("forward") is True) or self.nitro_timer > 0.0:
            heat_rate = ENGINE_HEAT_BASE_RATE + min(1.0, abs(self.speed) / 140.0) * ENGINE_HEAT_SPEED_RATE
            if self.nitro_timer > 0.0:
                heat_rate += ENGINE_NITRO_HEAT_RATE
            self.overheat_level = min(100.0, self.overheat_level + heat_rate * dt)
            if self.overheat_level >= 100.0:
                self.engine_on = False
                self.is_overheated = True
        else:
            cooling_rate = ENGINE_COOLING_OFF_RATE if not self.engine_on else ENGINE_COOLING_ON_RATE
            self.overheat_level = max(0.0, self.overheat_level - cooling_rate * dt)
            if self.is_overheated and self.overheat_level <= 30.0:
                self.is_overheated = False
        if controls.get("starter_jerk") is True and not self.is_off_track:
            self.starter_jerk_timer = 0.35
        self.nitro_timer = max(0.0, self.nitro_timer - dt)
        self.spikes_timer = max(0.0, self.spikes_timer - dt)
        if self.jump_velocity or self.jump_offset:
            self.jump_offset = max(0.0, self.jump_offset + self.jump_velocity * dt)
            self.jump_velocity -= 22.0 * dt
            if self.jump_offset == 0.0:
                self.jump_velocity = 0.0
        if self.nitro_timer > 0.0:
            self.speed = min(165.0, self.speed + 55.0 * dt)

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
            friction = OFF_TRACK_FRICTION if self.is_off_track else 6.0
            self.speed = (
                max(0.0, self.speed - friction * dt)
                if self.speed > 0
                else min(0.0, self.speed + friction * dt)
            )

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
        from shared.track_constants import CAR_ROOT_GROUND_OFFSET, TRACK_SURFACE_Z
        self.z = TRACK_SURFACE_Z + CAR_ROOT_GROUND_OFFSET + self.jump_offset
        return self.snapshot()

    def resolve_collision(self, other: "CarSimulator", radius: float = 2.4) -> bool:
        """Separate overlapping cars and exchange part of their normal velocity."""
        dx, dy = other.x - self.x, other.y - self.y
        distance = math.hypot(dx, dy)
        if distance >= radius:
            return False
        if distance < 1e-6:
            dx, dy, distance = 1.0, 0.0, 1.0
        nx, ny = dx / distance, dy / distance
        correction = (radius - distance) * 0.5
        self.x -= nx * correction
        self.y -= ny * correction
        other.x += nx * correction
        other.y += ny * correction

        relative_normal_speed = (
            (other.velocity_x - self.velocity_x) * nx
            + (other.velocity_y - self.velocity_y) * ny
        )
        if relative_normal_speed < 0.0:
            impulse = -0.65 * relative_normal_speed * 0.5
            self.velocity_x -= impulse * nx
            self.velocity_y -= impulse * ny
            other.velocity_x += impulse * nx
            other.velocity_y += impulse * ny
        return True

    def recover_to_checkpoint(self) -> dict[str, Any]:
        """Snap to the last selected center-of-road pad and mark the next snapshot."""
        self.x = self.checkpoint_x
        self.y = self.checkpoint_y
        # A recovery is a full reset onto the road plane, including an active jump.
        self.z = CAR_SPAWN_Z
        self.heading = self.checkpoint_heading
        self.speed = self.velocity_x = self.velocity_y = 0.0
        self.jump_offset = self.jump_velocity = 0.0
        self.engine_on = False
        self.starter_jerk_timer = 0.0
        self.is_off_track = False
        self.off_track_timer = 0.0
        self.just_recovered = True
        return self.snapshot()

    def set_recovery_checkpoint(self, x: float, y: float, heading: float) -> None:
        """Remember the last server-confirmed race checkpoint for off-track recovery."""
        self.checkpoint_x = float(x)
        self.checkpoint_y = float(y)
        self.checkpoint_heading = float(heading)

    def use_ability(self, ability: str) -> dict[str, Any] | None:
        """Apply one validated ability to authoritative car state."""
        if self.ability_used_this_lap:
            return None
        if ability == "nitro":
            if self.is_off_track or self.is_overheated:
                return None
            self.nitro_timer = 3.5
            self.engine_on = True
        elif ability == "coolant":
            self.coolant_timer = 3.0
            self.overheat_level = 0.0
            self.is_overheated = False
        elif ability == "pitstop":
            self.x, self.y = self.checkpoint_x, self.checkpoint_y
            self.heading = self.checkpoint_heading
            self.speed = self.velocity_x = self.velocity_y = 0.0
            self.is_off_track = False
        elif ability == "spikes":
            self.spikes_timer = 8.0
        elif ability == "jump":
            if self.jump_offset == 0.0:
                self.jump_velocity = 8.5
        elif ability == "oil":
            radians = math.radians(self.heading)
            self.ability_used_this_lap = True
            return {"x": self.x + math.sin(radians) * 3.5,
                    "y": self.y - math.cos(radians) * 3.5, "z": self.z}
        else:
            return None
        self.ability_used_this_lap = True
        return {"x": self.x, "y": self.y, "z": self.z}
