from panda3d.core import Vec3
import sys


class Character:
    def __init__(self, base, pos=Vec3(0, 0, 0)):
        self.base = base

        self.speed = 0.0
        self.max_speed = 35.0
        self.acceleration = 18.0
        self.friction = 6.0
        self.handbrake_friction = 22.0
        self.turn_speed = 50.0
        self.velocity_vec = Vec3(0, 0, 0)
        self.drift_factor = 0.85

        self.mouse_sensitivity = 40.0
        self.camera_pitch = 15.0
        self.camera_heading = 0.0

        try:
            self.model = base.render.attachNewNode("player_root")

            self.visual_model = base.loader.loadModel("models/car/source/Car.glb")
            self.visual_model.reparentTo(self.model)
        except OSError:
            print("Модель машины не найдена.")
            sys.exit(1)

        self.model.setPos(pos)

    def mouse_look(self, key_map, dt):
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
    def movement(self, key_map, dt):
        if key_map.get("handbrake"):
            if self.speed > 0:
                self.speed = max(0, self.speed - self.handbrake_friction * dt)
            elif self.speed < 0:
                self.speed = min(0, self.speed + self.handbrake_friction * dt)
        if key_map["forward"]:
            self.speed += self.acceleration * dt
        elif key_map["backward"]:
            self.speed -= self.acceleration * dt
        else:
            if self.speed > 0:
                self.speed = max(0, self.speed - self.friction * dt)
            elif self.speed < 0:
                self.speed = min(0, self.speed + self.friction * dt)

        self.speed = max(-self.max_speed / 2, min(self.max_speed, self.speed))

        current_turn_speed = self.turn_speed * 1.25 if key_map.get("handbrake") else self.turn_speed

        if abs(self.speed) > 1.0:
            direction = 1 if self.speed > 0 else -1
            if key_map["left"]:  self.model.setH(self.model.getH() + self.turn_speed * direction * dt)
            if key_map["right"]: self.model.setH(self.model.getH() - self.turn_speed * direction * dt)

        forward_vec = self.base.render.getRelativeVector(self.model, Vec3(0, self.speed, 0))
        speed_ratio = abs(self.speed) / self.max_speed
        current_grip = max(0.5, 4.0 * (1.0 - (speed_ratio * self.drift_factor)))

        if key_map.get("handbrake"):
            current_grip *= 0.25

        self.velocity_vec += (forward_vec - self.velocity_vec) * (current_grip * dt)
        self.model.setPos(self.model.getPos() + self.velocity_vec * dt)

    def get_pos(self):
        return self.model.getPos()
