from panda3d.core import Vec3
import sys
import math


class Character:
    def __init__(self, base, pos=Vec3(0, 0, 0), heading=90.0):
        self.base = base

        self.speed = 0.0
        self.max_speed = 120.0
        self.acceleration = 5.0
        self.friction = 6.0
        self.handbrake_friction = 4.5
        self.velocity_vec = Vec3(0, 0, 0)
        self.drift_factor = 0.50

        self.wheelbase = 2.7
        self.steer_angle = 0.0
        self.max_steer_angle = 20.0
        self.high_speed_steer_angle = 4.5
        self.steer_speed = 42.0
        self.steer_return_speed = 65.0

        self.yaw_rate = 0.0
        self.max_drift_slip_deg = 55.0
        self.visual_roll = 0.0
        self.visual_pitch = 0.0

        self.is_off_track = False
        self.off_track_friction = 26.0

        self.mouse_sensitivity = 40.0
        self.camera_pitch = 15.0
        self.camera_heading = 0.0

        self.engine_on = False
        self._last_engine_toggle_time = 0.0

        self.gear = 0
        self._starter_jerk_timer = 0.0
        self.gear_specs = {
            -1: (-15.0, 0.8),
            0: (0.0, 0.0),
            1: (30.0, 1.5),
            2: (50.0, 1.3),
            3: (70.0, 1.1),
            4: (90.0, 0.9),
            5: (120.5, 0.7),
            6: (140.0, 0.4),
        }
        self._last_shift_time = 0.0
        self._shift_cooldown = 0.15

        self.overheat_level = 0.0
        self.is_overheated = False
        self.max_gear_speed = 140.0

        try:
            self.model = base.render.attachNewNode("player_root")
            self.model.setPos(pos)
            self.model.setH(heading)

            self.visual_model = base.loader.loadModel("models/car/source/Car.glb")
            self.visual_model.reparentTo(self.model)
        except OSError:
            print("Модель машины не найдена")
            sys.exit(1)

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
        now = self.base.clock.getFrameTime()
        if now - self._last_engine_toggle_time < 0.25:
            return self.engine_on, False
        self._last_engine_toggle_time = now

        if self.engine_on:
            self.engine_on = False
            return False, False

        if self.is_overheated and self.is_off_track:
            return False, False

        if self.gear == 0:
            self.engine_on = True
            return True, False

        self._starter_jerk_timer = 0.35
        return False, True

    def update_engine_temp(self, key_map: dict[str, bool], dt: float) -> None:
        is_throttling = self.engine_on and key_map.get("forward", False)

        if is_throttling:
            speed_factor = min(1.0, abs(self.speed) / self.max_gear_speed)

            heat_rate = 0.25 + speed_factor * 2
            self.overheat_level = min(100.0, self.overheat_level + heat_rate * dt)

            if self.overheat_level >= 100.0:
                self.overheat_level = 100.0
                self.engine_on = False
                self.is_overheated = True
        else:
            cool_rate = 5.5 if not self.engine_on else 4.0
            self.overheat_level = max(0.0, self.overheat_level - cool_rate * dt)

            if self.is_overheated and self.overheat_level <= 30.0:
                self.is_overheated = False

    def movement(self, key_map: dict[str, bool], dt: float) -> None:
        if self.is_off_track and self.engine_on:
            self.engine_on = False

        self.update_engine_temp(key_map, dt)
        gear_limit, accel_mult = self.gear_specs[self.gear]

        if not self.engine_on and self._starter_jerk_timer > 0:
            self._starter_jerk_timer = max(0.0, self._starter_jerk_timer - dt)
            starter_crawl_speed = 1.5
            if self.gear > 0:
                self.speed = min(starter_crawl_speed, self.speed + 12.0 * dt)
            elif self.gear < 0:
                self.speed = max(-starter_crawl_speed, self.speed - 12.0 * dt)

        if key_map.get("handbrake"):
            if self.speed > 0:
                self.speed = max(0.0, self.speed - self.handbrake_friction * dt)
            elif self.speed < 0:
                self.speed = min(0.0, self.speed + self.handbrake_friction * dt)

        if self.engine_on and key_map["forward"] and self.gear != 0 and not key_map.get("clutch"):
            if self.gear > 0:
                if self.speed < gear_limit:
                    self.speed = min(gear_limit, self.speed + self.acceleration * accel_mult * dt)
                else:
                    self.speed = max(gear_limit, self.speed - self.friction * 1.5 * dt)
            elif self.gear == -1:
                if self.speed > gear_limit:
                    self.speed = max(gear_limit, self.speed - self.acceleration * accel_mult * dt)

        elif key_map["backward"]:
            brake_force = self.acceleration * 1.3
            if self.speed > 0:
                self.speed = max(0.0, self.speed - brake_force * dt)
            elif self.speed < 0:
                self.speed = min(0.0, self.speed + brake_force * dt)
        else:
            if self._starter_jerk_timer <= 0:
                current_friction = self.off_track_friction if self.is_off_track else self.friction
                if self.speed > 0:
                    self.speed = max(0.0, self.speed - current_friction * dt)
                elif self.speed < 0:
                    self.speed = min(0.0, self.speed + current_friction * dt)

        abs_speed = abs(self.speed)
        speed_norm = min(1.0, abs_speed / self.max_gear_speed)

        current_max_steer = (
                self.max_steer_angle
                - (self.max_steer_angle - self.high_speed_steer_angle) * (speed_norm ** 1.3)
        )

        target_steer = 0.0
        if key_map["left"] and not key_map["right"]:
            target_steer = current_max_steer
        elif key_map["right"] and not key_map["left"]:
            target_steer = -current_max_steer

        speed_steer_damping = 1.0 - 0.45 * speed_norm
        if target_steer != 0.0:
            steer_interp = min(1.0, (self.steer_speed / self.max_steer_angle) * 2.5 * speed_steer_damping * dt)
            self.steer_angle += (target_steer - self.steer_angle) * steer_interp
        else:
            return_interp = min(1.0, (self.steer_return_speed / self.max_steer_angle) * (1.4 + speed_norm) * dt)
            self.steer_angle += (0.0 - self.steer_angle) * return_interp
            if abs(self.steer_angle) < 0.05:
                self.steer_angle = 0.0

        forward_dir = self.base.render.getRelativeVector(self.model, Vec3(0, 1, 0))
        forward_dir.setZ(0)
        if forward_dir.length_squared() > 0.0001:
            forward_dir.normalize()

        vel_horiz = Vec3(self.velocity_vec.getX(), self.velocity_vec.getY(), 0)
        vel_len = vel_horiz.length()
        slip_angle_deg = 0.0

        if vel_len > 1.0 and self.speed > 0.5:
            vel_dir = vel_horiz / vel_len
            cross_z = forward_dir.getX() * vel_dir.getY() - forward_dir.getY() * vel_dir.getX()
            dot_val = max(-1.0, min(1.0, forward_dir.dot(vel_dir)))
            slip_angle_deg = math.degrees(math.atan2(cross_z, dot_val))

        target_yaw_rate = 0.0
        if abs_speed > 0.2:
            speed_ms = self.speed / 3.6
            steer_rad = math.radians(self.steer_angle)
            effective_wheelbase = 5.2

            if key_map.get("handbrake"):
                drift_boost = max(1.15, 2.25 * (1.0 - speed_norm * 0.35))
                raw_yaw = math.degrees((speed_ms / effective_wheelbase) * math.tan(steer_rad) * drift_boost)

                slip_ratio = abs(slip_angle_deg) / self.max_drift_slip_deg
                if slip_ratio > 0.8 and (raw_yaw * slip_angle_deg < 0):
                    raw_yaw *= max(0.15, 1.0 - (slip_ratio - 0.7) * 3.0)

                max_hb_yaw = max(48.0, 90.0 * (1.0 - speed_norm * 0.42))
                target_yaw_rate = max(-max_hb_yaw, min(max_hb_yaw, raw_yaw))
            else:
                grip_factor = max(0.24, 1.0 - (speed_norm * 0.68))
                raw_yaw = math.degrees((speed_ms / effective_wheelbase) * math.tan(steer_rad) * grip_factor)
                max_normal_yaw = max(18.0, 52.0 * (1.0 - speed_norm * 0.65))
                target_yaw_rate = max(-max_normal_yaw, min(max_normal_yaw, raw_yaw))

                if abs(slip_angle_deg) > 4.0 and self.speed > 5.0:
                    target_yaw_rate += slip_angle_deg * 1.15

        yaw_inertia = 14.0 if key_map.get("handbrake") else 12.0
        self.yaw_rate += (target_yaw_rate - self.yaw_rate) * min(1.0, yaw_inertia * dt)
        self.model.setH(self.model.getH() + self.yaw_rate * dt)

        forward_vec = self.base.render.getRelativeVector(self.model, Vec3(0, self.speed, 0))
        is_drifting = key_map.get("handbrake") or abs(slip_angle_deg) > 12.0

        if key_map.get("handbrake"):
            current_grip = max(0.65, 1.35 * (1.0 - speed_norm * 0.35))
        elif is_drifting and key_map.get("forward") and self.engine_on:
            current_grip = max(1.4, 2.6 * (1.0 - speed_norm * 0.3))
        else:
            current_grip = max(2.8, 8.2 * (1.0 - speed_norm * 0.45))

        self.velocity_vec += (forward_vec - self.velocity_vec) * min(1.0, current_grip * dt)
        self.model.setPos(self.model.getPos() + self.velocity_vec * dt)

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
    def get_pos(self) -> Vec3:
        return self.model.getPos()
