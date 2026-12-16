from panda3d.core import Vec3
import sys


class Character:
    """Local car controls and physics used outside server-authoritative races."""

    def __init__(self, base, pos=Vec3(0, 0, 0)):
        self.base = base

        self.speed = 0.0
        self.max_speed = 100.0
        self.acceleration = 5.0
        self.friction = 6.0
        self.handbrake_friction = 22.0
        self.turn_speed = 60.0
        self.full_turn_speed_threshold = 12.0
        self.velocity_vec = Vec3(0, 0, 0)
        self.drift_factor = 0.50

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
            3: (60.0, 1.1),
            4: (75.0, 0.9),
            5: (90.5, 0.7),
            6: (100.0, 0.5),
        }
        self._last_shift_time = 0.0
        self._shift_cooldown = 0.15

        try:
            self.model = base.render.attachNewNode("player_root")
            self.model.setPos(pos)

            self.visual_model = base.loader.loadModel("models/car/source/Car.glb")
            self.visual_model.reparentTo(self.model)
        except OSError:
            print("Модель машины не найдена")
            sys.exit(1)

    def mouse_look(self, key_map: dict[str, bool], dt: float) -> None:
        """Rotate the chase camera from relative mouse movement while RMB is held."""
        if not key_map["rmb"]:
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
        """Shift at most to sixth gear; changing gear requires the clutch."""
        if not clutch_pressed:
            return False
        if self.gear < 6:
            self.gear += 1
            return True
        return False

    def shift_down(self, clutch_pressed: bool = False) -> bool:
        """Shift down to reverse at most; changing gear requires the clutch."""
        if not clutch_pressed:
            return False
        if self.gear > -1:
            self.gear -= 1
            return True
        return False

    def toggle_engine(self) -> tuple[bool, bool]:
        """Toggle the engine or report that a non-neutral start needs a jerk."""
        now = self.base.clock.getFrameTime()
        if now - self._last_engine_toggle_time < 0.25:
            return self.engine_on, False
        self._last_engine_toggle_time = now

        if self.engine_on:
            self.engine_on = False
            return False, False

        if self.gear == 0:
            self.engine_on = True
            return True, False

        self._starter_jerk_timer = 0.35
        return False, True

    def movement(self, key_map: dict[str, bool], dt: float) -> None:
        """Advance local speed, steering, drift velocity, and model position for one frame."""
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
                if self.speed > 0:
                    self.speed = max(0.0, self.speed - self.friction * dt)
                elif self.speed < 0:
                    self.speed = min(0.0, self.speed + self.friction * dt)

        abs_speed = abs(self.speed)
        if abs_speed > 0.2:
            turn_factor = min(1.0, abs_speed / self.full_turn_speed_threshold)
            current_turn_speed = self.turn_speed * turn_factor

            if key_map.get("handbrake"):
                current_turn_speed *= 1.25

            direction = 1 if self.speed > 0 else -1
            if key_map["left"]:
                self.model.setH(self.model.getH() + current_turn_speed * direction * dt)
            if key_map["right"]:
                self.model.setH(self.model.getH() - current_turn_speed * direction * dt)

        forward_vec = self.base.render.getRelativeVector(self.model, Vec3(0, self.speed, 0))
        speed_ratio = abs(self.speed) / self.max_speed
        current_grip = max(2.0, 7.0 * (1.0 - (speed_ratio * self.drift_factor)))

        if key_map.get("handbrake"):
            current_grip *= 0.35

        self.velocity_vec += (forward_vec - self.velocity_vec) * (current_grip * dt)
        self.model.setPos(self.model.getPos() + self.velocity_vec * dt)

    def get_pos(self) -> Vec3:
        """Return the car root position in the scene's local render coordinates."""
        return self.model.getPos()
