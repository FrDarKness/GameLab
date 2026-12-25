"""Pure driving equations shared by the solo client and authoritative server."""

from __future__ import annotations

import math
from dataclasses import dataclass

from shared.track_constants import OFF_TRACK_FRICTION


# Keep the gear curve and steering constants in one place so online and offline
# cars respond to the same controls.
GEAR_SPECS: dict[int, tuple[float, float]] = {
    -1: (-15.0, 0.8),
    0: (0.0, 0.0),
    1: (30.0, 1.5),
    2: (50.0, 1.3),
    3: (70.0, 1.1),
    4: (90.0, 0.9),
    5: (120.5, 0.7),
    6: (140.0, 0.4),
}

DRIVE_ACCELERATION = 5.0
ROAD_FRICTION = 6.0
HANDBRAKE_FRICTION = 4.5
MAX_GEAR_SPEED = 140.0
MAX_DRIFT_SLIP_DEG = 55.0
MAX_STEER_ANGLE_DEG = 20.0
HIGH_SPEED_STEER_ANGLE_DEG = 4.5
STEER_SPEED_DEG = 42.0
STEER_RETURN_SPEED_DEG = 65.0
EFFECTIVE_WHEELBASE = 5.2


@dataclass(frozen=True)
class DrivingMotionState:
    """The small numeric state needed to integrate one planar car step."""

    x: float = 0.0
    y: float = 0.0
    heading: float = 0.0
    speed: float = 0.0
    velocity_x: float = 0.0
    velocity_y: float = 0.0
    steer_angle: float = 0.0
    yaw_rate: float = 0.0


@dataclass(frozen=True)
class DrivingMotionInput:
    """Validated controls plus engine state for one physics step."""

    gear: int = 0
    engine_on: bool = False
    starter_jerk_timer: float = 0.0
    is_off_track: bool = False
    forward: bool = False
    backward: bool = False
    left: bool = False
    right: bool = False
    handbrake: bool = False
    clutch: bool = False


@dataclass(frozen=True)
class DrivingMotionResult:
    """Updated numeric motion and the slip data used by client visuals/audio."""

    state: DrivingMotionState
    starter_jerk_timer: float
    slip_angle_deg: float
    speed_norm: float


def calculate_slip_angle(
    heading: float,
    velocity_x: float,
    velocity_y: float,
    speed: float,
) -> float:
    """Measure planar velocity against the car's Panda +Y forward direction."""
    velocity_length = math.hypot(velocity_x, velocity_y)
    if velocity_length <= 1.0 or speed <= 0.5:
        return 0.0

    heading_rad = math.radians(heading)
    forward_x = -math.sin(heading_rad)
    forward_y = math.cos(heading_rad)
    cross_z = forward_x * velocity_y - forward_y * velocity_x
    dot = max(-1.0, min(1.0, forward_x * velocity_x / velocity_length
                        + forward_y * velocity_y / velocity_length))
    return math.degrees(math.atan2(cross_z / velocity_length, dot))


def advance_driving_motion(
    state: DrivingMotionState,
    controls: DrivingMotionInput,
    dt: float,
) -> DrivingMotionResult:
    """Apply Character's speed, steering, yaw, and grip equations without Panda nodes."""
    dt = max(0.0, float(dt))
    gear = controls.gear if controls.gear in GEAR_SPECS else 0
    gear_limit, acceleration_multiplier = GEAR_SPECS[gear]
    speed = state.speed
    starter_timer = controls.starter_jerk_timer

    if not controls.engine_on and starter_timer > 0.0:
        starter_timer = max(0.0, starter_timer - dt)
        if gear > 0:
            speed = min(1.5, speed + 12.0 * dt)
        elif gear < 0:
            speed = max(-1.5, speed - 12.0 * dt)

    if controls.handbrake:
        if speed > 0.0:
            speed = max(0.0, speed - HANDBRAKE_FRICTION * dt)
        elif speed < 0.0:
            speed = min(0.0, speed + HANDBRAKE_FRICTION * dt)

    if controls.engine_on and controls.forward and gear != 0 and not controls.clutch:
        if gear > 0:
            if speed < gear_limit:
                speed = min(
                    gear_limit,
                    speed + DRIVE_ACCELERATION * acceleration_multiplier * dt,
                )
            else:
                speed = max(gear_limit, speed - ROAD_FRICTION * 1.5 * dt)
        elif gear == -1 and speed > gear_limit:
            speed = max(
                gear_limit,
                speed - DRIVE_ACCELERATION * acceleration_multiplier * dt,
            )
    elif controls.backward:
        brake_force = DRIVE_ACCELERATION * 1.3
        if speed > 0.0:
            speed = max(0.0, speed - brake_force * dt)
        elif speed < 0.0:
            speed = min(0.0, speed + brake_force * dt)
    elif starter_timer <= 0.0:
        friction = OFF_TRACK_FRICTION if controls.is_off_track else ROAD_FRICTION
        if speed > 0.0:
            speed = max(0.0, speed - friction * dt)
        elif speed < 0.0:
            speed = min(0.0, speed + friction * dt)

    speed_norm = min(1.0, abs(speed) / MAX_GEAR_SPEED)
    current_max_steer = MAX_STEER_ANGLE_DEG - (
        MAX_STEER_ANGLE_DEG - HIGH_SPEED_STEER_ANGLE_DEG
    ) * (speed_norm ** 1.3)
    target_steer = 0.0
    if controls.left and not controls.right:
        target_steer = current_max_steer
    elif controls.right and not controls.left:
        target_steer = -current_max_steer

    steer_angle = state.steer_angle
    speed_steer_damping = 1.0 - 0.45 * speed_norm
    if target_steer != 0.0:
        steer_interp = min(
            1.0,
            (STEER_SPEED_DEG / MAX_STEER_ANGLE_DEG) * 2.5 * speed_steer_damping * dt,
        )
        steer_angle += (target_steer - steer_angle) * steer_interp
    else:
        return_interp = min(
            1.0,
            (STEER_RETURN_SPEED_DEG / MAX_STEER_ANGLE_DEG) * (1.4 + speed_norm) * dt,
        )
        steer_angle += (0.0 - steer_angle) * return_interp
        if abs(steer_angle) < 0.05:
            steer_angle = 0.0

    slip_angle = calculate_slip_angle(
        state.heading, state.velocity_x, state.velocity_y, speed
    )
    target_yaw_rate = 0.0
    if abs(speed) > 0.2:
        speed_ms = speed / 3.6
        steer_rad = math.radians(steer_angle)
        if controls.handbrake:
            drift_boost = max(1.15, 2.25 * (1.0 - speed_norm * 0.35))
            raw_yaw = math.degrees(
                (speed_ms / EFFECTIVE_WHEELBASE) * math.tan(steer_rad) * drift_boost
            )
            slip_ratio = abs(slip_angle) / MAX_DRIFT_SLIP_DEG
            if slip_ratio > 0.8 and raw_yaw * slip_angle < 0.0:
                raw_yaw *= max(0.15, 1.0 - (slip_ratio - 0.7) * 3.0)
            max_handbrake_yaw = max(48.0, 90.0 * (1.0 - speed_norm * 0.42))
            target_yaw_rate = max(-max_handbrake_yaw, min(max_handbrake_yaw, raw_yaw))
        else:
            grip_factor = max(0.24, 1.0 - speed_norm * 0.68)
            raw_yaw = math.degrees(
                (speed_ms / EFFECTIVE_WHEELBASE) * math.tan(steer_rad) * grip_factor
            )
            max_normal_yaw = max(18.0, 52.0 * (1.0 - speed_norm * 0.65))
            target_yaw_rate = max(-max_normal_yaw, min(max_normal_yaw, raw_yaw))
            if abs(slip_angle) > 4.0 and speed > 5.0:
                target_yaw_rate += slip_angle * 1.15

    yaw_inertia = 14.0 if controls.handbrake else 12.0
    yaw_rate = state.yaw_rate + (target_yaw_rate - state.yaw_rate) * min(1.0, yaw_inertia * dt)
    heading = state.heading + yaw_rate * dt
    heading_rad = math.radians(heading)
    forward_x = -math.sin(heading_rad) * speed
    forward_y = math.cos(heading_rad) * speed

    if controls.handbrake:
        current_grip = max(0.65, 1.35 * (1.0 - speed_norm * 0.35))
    elif (controls.forward and controls.engine_on) and abs(slip_angle) > 12.0:
        current_grip = max(1.4, 2.6 * (1.0 - speed_norm * 0.3))
    else:
        current_grip = max(2.8, 8.2 * (1.0 - speed_norm * 0.45))
    grip_step = min(1.0, current_grip * dt)
    velocity_x = state.velocity_x + (forward_x - state.velocity_x) * grip_step
    velocity_y = state.velocity_y + (forward_y - state.velocity_y) * grip_step
    new_state = DrivingMotionState(
        x=state.x + velocity_x * dt,
        y=state.y + velocity_y * dt,
        heading=heading,
        speed=speed,
        velocity_x=velocity_x,
        velocity_y=velocity_y,
        steer_angle=steer_angle,
        yaw_rate=yaw_rate,
    )
    return DrivingMotionResult(new_state, starter_timer, slip_angle, speed_norm)
