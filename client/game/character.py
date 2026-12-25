from panda3d.core import Vec3
import sys
import math
import logging
from pathlib import Path
from typing import Any
from panda3d.core import Filename
from shared.driving_physics import (
    DRIVE_ACCELERATION,
    GEAR_SPECS,
    HANDBRAKE_FRICTION,
    HIGH_SPEED_STEER_ANGLE_DEG,
    MAX_DRIFT_SLIP_DEG,
    MAX_GEAR_SPEED,
    MAX_STEER_ANGLE_DEG,
    ROAD_FRICTION,
    STEER_RETURN_SPEED_DEG,
    STEER_SPEED_DEG,
    DrivingMotionInput,
    DrivingMotionState,
    advance_driving_motion,
    calculate_slip_angle,
)
from shared.track_constants import (
    ENGINE_COOLING_OFF_RATE,
    ENGINE_COOLING_ON_RATE,
    ENGINE_HEAT_BASE_RATE,
    ENGINE_HEAT_SPEED_RATE,
    ENGINE_NITRO_HEAT_RATE,
    OFF_TRACK_FRICTION,
)

logger = logging.getLogger(__name__)


def _load_vehicle_sound(base: Any, sound_dir: Path, filename: str) -> Any | None:
    """Try an OS-correct absolute path, then Panda's existing virtual path."""
    absolute_path = Filename.from_os_specific(str(sound_dir / filename)).getFullpath()
    for candidate in (absolute_path, f"sounds/{filename}"):
        try:
            sound = base.loader.loadSfx(candidate)
        except Exception as exc:
            logger.debug("Panda3D could not load vehicle sound %s: %s", candidate, exc)
            continue
        if sound is not None:
            return sound
    logger.warning("Vehicle sound asset could not be loaded: %s", sound_dir / filename)
    return None


class Character:
    def __init__(self, base, pos=Vec3(0, 0, 0), heading=90.0):
        self.base = base

        self.speed = 0.0
        self.max_speed = 120.0
        self.acceleration = DRIVE_ACCELERATION
        self.friction = ROAD_FRICTION
        self.handbrake_friction = HANDBRAKE_FRICTION
        self.velocity_vec = Vec3(0, 0, 0)
        self.drift_factor = 0.50

        self.wheelbase = 2.7
        self.steer_angle = 0.0
        self.max_steer_angle = MAX_STEER_ANGLE_DEG
        self.high_speed_steer_angle = HIGH_SPEED_STEER_ANGLE_DEG
        self.steer_speed = STEER_SPEED_DEG
        self.steer_return_speed = STEER_RETURN_SPEED_DEG

        self.yaw_rate = 0.0
        self.max_drift_slip_deg = MAX_DRIFT_SLIP_DEG
        self.visual_roll = 0.0
        self.visual_pitch = 0.0

        self.is_off_track = False
        self.off_track_friction = OFF_TRACK_FRICTION

        self.mouse_sensitivity = 40.0
        self.camera_pitch = 15.0
        self.camera_heading = 0.0

        self.engine_on = False
        self._last_engine_toggle_time = 0.0

        self.gear = 0
        self._starter_jerk_timer = 0.0
        self.gear_specs = GEAR_SPECS
        self._last_shift_time = 0.0
        self._shift_cooldown = 0.15

        self.overheat_level = 0.0
        self.is_overheated = False
        self.max_gear_speed = MAX_GEAR_SPEED

        self.nitro_timer = 0.0
        self.coolant_timer = 0.0
        self.spiked_tires_timer = 0.0
        self.oil_slip_timer = 0.0
        self.oil_spin_dir = 1.0

        self.z_velocity = 0.0
        self.jump_offset = 0.0
        self.is_airborne = False

        self.off_track_timer = 0.0
        self.off_track_limit = 5.0
        self.last_checkpoint_pos = Vec3(pos)
        self.last_checkpoint_heading = heading

        try:
            self.model = base.render.attachNewNode("player_root")
            self.model.setPos(pos)
            self.model.setH(heading)

            self.visual_model = self.model.attachNewNode("vehicle_visual_root")
            self.vehicle_model = base.loader.loadModel("models/car/source/Car.glb")
            self.vehicle_model.reparentTo(self.visual_model)

            self._init_ability_visuals()
        except OSError:
            print("Модель машины не найдена")
            sys.exit(1)

        self.rpm = 0.0
        self.idle_rpm = 850.0
        self.max_rpm = 7500.0

        sound_dir = Path(__file__).resolve().parent / "sounds"
        self.engine_sound = _load_vehicle_sound(base, sound_dir, "engine_loop_01.mp3")
        if self.engine_sound is not None:
            self.engine_sound.setLoop(True)
            self.engine_sound.setVolume(0.35)

        self.tire_sound = _load_vehicle_sound(base, sound_dir, "tire_screech.wav")
        if self.tire_sound is not None:
            self.tire_sound.setLoop(True)
            self.tire_sound.setVolume(0.0)

    def _init_ability_visuals(self) -> None:
        from panda3d.core import (
            CardMaker,
            Geom,
            GeomNode,
            GeomTriangles,
            GeomVertexData,
            GeomVertexFormat,
            GeomVertexWriter,
            TransparencyAttrib,
        )
        self.nitro_fx = self.visual_model.attachNewNode("nitro_fx")
        self.nitro_fx.setPos(0, -2.05, 0.42)
        self.nitro_fx.setTransparency(TransparencyAttrib.MAlpha)

        def make_flame_cone(length: float, width: float, base_col: tuple, tip_col: tuple) -> GeomNode:
            vformat = GeomVertexFormat.getV3c4()
            vdata = GeomVertexData("flame", vformat, Geom.UHStatic)
            vdata.setNumRows(5)
            vw = GeomVertexWriter(vdata, "vertex")
            cw = GeomVertexWriter(vdata, "color")

            verts = [
                (-width, 0.0, 0.0),
                (width, 0.0, 0.0),
                (0.0, 0.0, width * 0.7),
                (0.0, 0.0, -width * 0.7),
                (0.0, -length, 0.0),
            ]
            for i, p in enumerate(verts):
                vw.addData3(*p)
                cw.addData4(*(tip_col if i == 4 else base_col))

            tris = GeomTriangles(Geom.UHStatic)
            tris.addVertices(0, 1, 4)
            tris.addVertices(1, 0, 4)
            tris.addVertices(2, 3, 4)
            tris.addVertices(3, 2, 4)

            geom = Geom(vdata)
            geom.addPrimitive(tris)
            node = GeomNode("flame_cone")
            node.addGeom(geom)
            return node

        self.nitro_outer = self.nitro_fx.attachNewNode(
            make_flame_cone(2.2, 0.36, (0.10, 0.55, 1.0, 0.85), (0.05, 0.25, 0.95, 0.0))
        )
        self.nitro_inner = self.nitro_fx.attachNewNode(
            make_flame_cone(1.35, 0.18, (0.85, 0.96, 1.0, 0.95), (0.25, 0.78, 1.0, 0.1))
        )
        self.nitro_fx.hide()

        cm = CardMaker("fx_card")
        cm.setFrame(-1.05, 1.05, -1.15, 1.15)
        self.coolant_fx = self.visual_model.attachNewNode(cm.generate())
        self.coolant_fx.setPos(0, 1.0, 0.85)
        self.coolant_fx.setP(-90)
        self.coolant_fx.setColor(0.35, 0.95, 1.0, 0.40)
        self.coolant_fx.setTransparency(TransparencyAttrib.MAlpha)
        self.coolant_fx.hide()

        self.spikes_fx = self.visual_model.attachNewNode("spikes_fx")

        def make_spike_pyramid(radius: float, height: float) -> GeomNode:
            vformat = GeomVertexFormat.getV3c4()
            vdata = GeomVertexData("spike", vformat, Geom.UHStatic)
            vdata.setNumRows(5)
            vw = GeomVertexWriter(vdata, "vertex")
            cw = GeomVertexWriter(vdata, "color")

            base_col = (0.35, 0.38, 0.44, 1.0)
            tip_col = (0.96, 0.98, 1.0, 1.0)

            pts = [
                (-radius, -radius, 0.0),
                (radius, -radius, 0.0),
                (radius, radius, 0.0),
                (-radius, radius, 0.0),
                (0.0, 0.0, height),
            ]
            for i, p in enumerate(pts):
                vw.addData3(*p)
                cw.addData4(*(tip_col if i == 4 else base_col))

            tris = GeomTriangles(Geom.UHStatic)
            for a, b in ((0, 1), (1, 2), (2, 3), (3, 0)):
                tris.addVertices(a, b, 4)
                tris.addVertices(b, a, 4)

            geom = Geom(vdata)
            geom.addPrimitive(tris)
            node = GeomNode("spike_pyramid")
            node.addGeom(geom)
            return node

        spike_geom = make_spike_pyramid(0.07, 0.28)
        for sx in (-1.02, 1.02):
            for sy in (-1.35, 1.35):
                wheel_cluster = self.spikes_fx.attachNewNode("wheel_spikes")
                wheel_cluster.setPos(sx, sy, 0.34)
                wheel_cluster.setR(-90 if sx > 0 else 90)
                for offset_y, offset_z in ((0.0, 0.0), (-0.14, 0.08), (0.14, -0.08)):
                    sp = wheel_cluster.attachNewNode(spike_geom)
                    sp.setPos(offset_y, offset_z, 0.0)
        self.spikes_fx.hide()

    def activate_nitro(self) -> None:
        # Nitro must not bypass the off-track engine lock.
        if self.is_off_track:
            return
        self.nitro_timer = 3.5
        self.engine_on = True
        self.nitro_fx.show()

    def activate_coolant(self) -> None:
        self.overheat_level = 0.0
        self.is_overheated = False
        self.coolant_timer = 3.0
        self.coolant_fx.show()

    def activate_spiked_tires(self) -> None:
        self.spiked_tires_timer = 8.0
        self.oil_slip_timer = 0.0
        self.spikes_fx.show()

    def activate_jump(self) -> None:
        if not self.is_airborne:
            self.z_velocity = 8.5
            self.is_airborne = True

    def trigger_oil_slip(self) -> None:
        if self.spiked_tires_timer > 0.0:
            return
        if self.oil_slip_timer <= 0.0:
            self.oil_slip_timer = 2.0
            self.oil_spin_dir = 1.0 if self.yaw_rate >= 0 else -1.0

    def reset_abilities(self) -> None:
        self.nitro_timer = 0.0
        self.coolant_timer = 0.0
        self.spiked_tires_timer = 0.0
        self.oil_slip_timer = 0.0
        self.z_velocity = 0.0
        self.jump_offset = 0.0
        self.is_airborne = False
        self.off_track_timer = 0.0
        self.nitro_fx.hide()
        self.coolant_fx.hide()
        self.spikes_fx.hide()
        if self.engine_sound is not None and self.engine_sound.status() == self.engine_sound.PLAYING:
            self.engine_sound.stop()
        if self.tire_sound is not None and self.tire_sound.status() == self.tire_sound.PLAYING:
            self.tire_sound.stop()

    def reset_for_race(self, pos: Vec3, heading: float) -> None:
        """Clear transient driving state and place the car at its new race spawn."""
        self.model.setPos(pos)
        self.model.setH(heading)
        self.speed = 0.0
        self.velocity_vec = Vec3(0, 0, 0)
        self.engine_on = False
        self.gear = 0
        self._starter_jerk_timer = 0.0
        self._last_engine_toggle_time = 0.0
        self.steer_angle = 0.0
        self.yaw_rate = 0.0
        self.visual_roll = 0.0
        self.visual_pitch = 0.0
        self.is_off_track = False
        self.off_track_timer = 0.0
        self.overheat_level = 0.0
        self.is_overheated = False
        self.reset_abilities()
        self.last_checkpoint_pos = Vec3(pos)
        self.last_checkpoint_heading = heading

    def mouse_look(self, key_map: dict[str, bool], dt: float) -> None:
        if not key_map["rmb"]:
            return_speed = min(1.0, 8.0 * dt)
            self.camera_heading += (0.0 - self.camera_heading) * return_speed
            self.camera_pitch += (15.0 - self.camera_pitch) * return_speed
            return

        if not self.base.mouseWatcherNode.hasMouse():
            return

        md = self.base.win.getPointer(0)
        center_x = self.base.win.getProperties().getXSize() / 2
        center_y = self.base.win.getProperties().getYSize() / 2

        self.base.win.movePointer(0, int(center_x), int(center_y))

        self.camera_heading -= (md.getX() - center_x) * self.mouse_sensitivity * dt
        self.camera_pitch += (md.getY() - center_y) * self.mouse_sensitivity * dt
        self.camera_pitch = max(5.0, min(60.0, self.camera_pitch))

    def shift_up(self, clutch_pressed: bool = False) -> bool:
        if not clutch_pressed:
            return False
        if self.gear < 6:
            self.gear += 1
            return True
        return False

    def shift_down(self, clutch_pressed: bool = False) -> bool:
        if not clutch_pressed:
            return False
        if self.gear > -1:
            self.gear -= 1
            return True
        return False

    def toggle_engine(self) -> tuple[bool, bool]:
        # Keep the engine locked until the car has returned to the track.
        if self.is_off_track:
            self.engine_on = False
            self._starter_jerk_timer = 0.0
            return False, False

        now = self.base.clock.getFrameTime()
        if now - self._last_engine_toggle_time < 0.25:
            return self.engine_on, False
        self._last_engine_toggle_time = now

        if self.engine_on:
            self.engine_on = False
            return False, False

        if self.is_overheated and self.overheat_level > 30.0:
            return False, False

        if self.gear == 0:
            self.engine_on = True
            return True, False

        self._starter_jerk_timer = 0.35
        return False, True

    def update_engine_temp(self, key_map: dict[str, bool], dt: float) -> None:
        if self.coolant_timer > 0.0:
            self.coolant_timer = max(0.0, self.coolant_timer - dt)
            self.overheat_level = 0.0
            self.is_overheated = False
            if self.coolant_timer <= 0.0:
                self.coolant_fx.hide()
            return

        is_throttling = (self.engine_on and key_map.get("forward", False)) or self.nitro_timer > 0.0
        if is_throttling:
            speed_factor = min(1.0, abs(self.speed) / self.max_gear_speed)
            heat_rate = ENGINE_HEAT_BASE_RATE + speed_factor * ENGINE_HEAT_SPEED_RATE
            if self.nitro_timer > 0.0:
                heat_rate += ENGINE_NITRO_HEAT_RATE
            self.overheat_level = min(100.0, self.overheat_level + heat_rate * dt)
            if self.overheat_level >= 100.0:
                self.overheat_level = 100.0
                self.engine_on = False
                self.is_overheated = True
                self.nitro_timer = 0.0
                self.nitro_fx.hide()
        else:
            cool_rate = ENGINE_COOLING_OFF_RATE if not self.engine_on else ENGINE_COOLING_ON_RATE
            self.overheat_level = max(0.0, self.overheat_level - cool_rate * dt)
            if self.is_overheated and self.overheat_level <= 30.0:
                self.is_overheated = False

    def update_engine_sound(self, key_map: dict[str, bool], dt: float) -> None:
        if self.engine_sound is None:
            return

        if not self.engine_on and self._starter_jerk_timer <= 0.0:
            if self.engine_sound.status() == self.engine_sound.PLAYING:
                self.engine_sound.stop()
            self.rpm = 0.0
            return

        if self.engine_sound.status() != self.engine_sound.PLAYING:
            self.engine_sound.play()

        if not self.engine_on and self._starter_jerk_timer > 0.0:
            self.rpm = 350.0
            self.engine_sound.setPlayRate(0.55)
            self.engine_sound.setVolume(0.45)
            return

        throttle = key_map.get("forward", False) or (self.nitro_timer > 0.0)
        clutch = key_map.get("clutch", False)

        if self.gear == 0 or clutch:
            target_rpm = self.max_rpm if throttle else self.idle_rpm
            rpm_inertia = 7.5 if throttle else 4.5
        else:
            gear_limit = abs(self.gear_specs[self.gear][0])
            gear_ratio = min(1.25, abs(self.speed) / max(1.0, gear_limit))
            target_rpm = self.idle_rpm + gear_ratio * (self.max_rpm - self.idle_rpm)
            if self.nitro_timer > 0.0:
                target_rpm = min(self.max_rpm * 1.1, target_rpm + 900.0)
            rpm_inertia = 14.0

        self.rpm += (target_rpm - self.rpm) * min(1.0, rpm_inertia * dt)

        if self.rpm >= self.max_rpm * 0.98:
            self.rpm -= 250.0 * abs(math.sin(self.base.clock.getFrameTime() * 45.0))

        rpm_norm = max(0.0, min(1.2, (self.rpm - self.idle_rpm) / (self.max_rpm - self.idle_rpm)))
        play_rate = 0.65 + rpm_norm * 1.80
        self.engine_sound.setPlayRate(play_rate)

        base_vol = 0.35 + rpm_norm * 0.35
        load_boost = 0.25 if throttle else 0.0
        self.engine_sound.setVolume(min(1.0, base_vol + load_boost))

    def update_tire_sound(self, key_map: dict[str, bool], slip_angle_deg: float = 0.0) -> None:
        if self.tire_sound is None:
            return

        abs_speed = abs(self.speed)
        on_asphalt = not self.is_off_track and not self.is_airborne

        braking_or_clutch = (
                key_map.get("backward", False)
                or key_map.get("handbrake", False)
        )
        is_skidding = abs(slip_angle_deg) > 14.0

        if on_asphalt and abs_speed > 8.0 and (braking_or_clutch or is_skidding):
            if self.tire_sound.status() != self.tire_sound.PLAYING:
                self.tire_sound.play()

            speed_ratio = min(1.0, abs_speed / 90.0)
            intensity = 0.45 + 0.55 * speed_ratio
            if key_map.get("handbrake") or is_skidding:
                intensity = min(1.0, intensity + 0.25)

            self.tire_sound.setVolume(intensity)
            self.tire_sound.setPlayRate(0.85 + 0.35 * speed_ratio)
        else:
            if self.tire_sound.status() == self.tire_sound.PLAYING:
                self.tire_sound.stop()

    def update_multiplayer_audio(self, key_map: dict[str, bool], dt: float) -> None:
        """Drive the existing engine and tire loops from authoritative online state."""
        self._starter_jerk_timer = max(0.0, self._starter_jerk_timer - max(0.0, dt))
        slip_angle = calculate_slip_angle(
            self.model.getH(),
            self.velocity_vec.getX(),
            self.velocity_vec.getY(),
            self.speed,
        )
        self.update_engine_sound(key_map, dt)
        self.update_tire_sound(key_map, slip_angle)

    def stop_vehicle_audio(self) -> None:
        """Stop looping vehicle audio when an online race is not active."""
        self.rpm = 0.0
        for sound in (self.engine_sound, self.tire_sound):
            if sound is not None and sound.status() == sound.PLAYING:
                sound.stop()

    def movement(self, key_map: dict[str, bool], dt: float) -> None:
        if self.spiked_tires_timer > 0.0:
            self.spiked_tires_timer = max(0.0, self.spiked_tires_timer - dt)
            if self.spiked_tires_timer <= 0.0:
                self.spikes_fx.hide()

        if self.is_airborne:
            self.jump_offset += self.z_velocity * dt
            self.z_velocity -= 22.0 * dt
            if self.jump_offset <= 0.0:
                self.jump_offset = 0.0
                self.z_velocity = 0.0
                self.is_airborne = False

        if self.nitro_timer > 0.0:
            self.nitro_timer = max(0.0, self.nitro_timer - dt)
            self.speed = min(165.0, self.speed + 55.0 * dt)
            flicker = 0.85 + 0.35 * abs(math.sin(self.nitro_timer * 38.0))
            self.nitro_outer.setSy(flicker)
            self.nitro_inner.setSy(1.15 - 0.25 * flicker)
            if self.nitro_timer <= 0.0:
                self.nitro_fx.hide()

        if self.oil_slip_timer > 0.0:
            self.oil_slip_timer = max(0.0, self.oil_slip_timer - dt)
            self.model.setH(self.model.getH() + 240.0 * self.oil_spin_dir * dt)
            self.model.setPos(self.model.getPos() + self.velocity_vec * dt)
            self.update_engine_sound(key_map, dt)
            return

        if self.is_off_track and self.engine_on:
            self.engine_on = False
        if self.is_off_track:
            self._starter_jerk_timer = 0.0

        self.update_engine_temp(key_map, dt)
        motion = DrivingMotionState(
            x=self.model.getX(),
            y=self.model.getY(),
            heading=self.model.getH(),
            speed=self.speed,
            velocity_x=self.velocity_vec.getX(),
            velocity_y=self.velocity_vec.getY(),
            steer_angle=self.steer_angle,
            yaw_rate=self.yaw_rate,
        )
        motion_result = advance_driving_motion(
            motion,
            DrivingMotionInput(
                gear=self.gear,
                engine_on=self.engine_on,
                starter_jerk_timer=self._starter_jerk_timer,
                is_off_track=self.is_off_track,
                forward=bool(key_map.get("forward")),
                backward=bool(key_map.get("backward")),
                left=bool(key_map.get("left")),
                right=bool(key_map.get("right")),
                handbrake=bool(key_map.get("handbrake")),
                clutch=bool(key_map.get("clutch")),
            ),
            dt,
        )
        motion = motion_result.state
        self.speed = motion.speed
        self.steer_angle = motion.steer_angle
        self.yaw_rate = motion.yaw_rate
        self._starter_jerk_timer = motion_result.starter_jerk_timer
        self.velocity_vec.setX(motion.velocity_x)
        self.velocity_vec.setY(motion.velocity_y)
        self.model.setX(motion.x)
        self.model.setY(motion.y)
        self.model.setH(motion.heading)
        speed_norm = motion_result.speed_norm
        slip_angle_deg = motion_result.slip_angle_deg

        target_roll = -(self.yaw_rate * 0.085) * speed_norm - (slip_angle_deg * 0.08)
        target_roll = max(-6.5, min(6.5, target_roll))

        target_pitch = 0.0
        if key_map.get("handbrake") or key_map.get("backward"):
            target_pitch = -2.2 * speed_norm
        elif key_map.get("forward") and self.engine_on and self.gear > 0:
            target_pitch = 1.6 * (1.0 - speed_norm * 0.5)

        self.visual_roll += (target_roll - self.visual_roll) * min(1.0, 8.0 * dt)
        self.visual_pitch += (target_pitch - self.visual_pitch) * min(1.0, 7.0 * dt)
        self.visual_model.setR(self.visual_roll)
        self.visual_model.setP(self.visual_pitch)
        self.update_engine_sound(key_map, dt)
        self.update_tire_sound(key_map, slip_angle_deg)

    def get_pos(self) -> Vec3:
        return self.model.getPos()
