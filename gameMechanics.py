import os
import sys
from direct.showbase.ShowBase import ShowBase
from panda3d.core import WindowProperties, Vec3, ClockObject, Filename, getModelPath
from panda3d.core import CollisionTraverser, CollisionNode, CollisionRay, CollisionHandlerQueue, CollideMask
from panda3d.core import DirectionalLight, AmbientLight, KeyboardButton


from character import Character
from map import Map


class GameMechanics(ShowBase):
    def __init__(self):
        super().__init__()

        project_dir = os.path.dirname(os.path.abspath(__file__))
        vfs_path = Filename.from_os_specific(project_dir).getFullpath()
        getModelPath().append_path(vfs_path)

        self.render.setLightOff()

        self.clock = ClockObject.getGlobalClock()

        self.terrain = Map(self)
        self.player = Character(self, Vec3(0, 0, 10))

        self.camera_drift_offset = 0.0

        dlight = DirectionalLight('dlight')
        dlight.setColor((1, 1, 1, 1))
        dlnp = self.render.attachNewNode(dlight)
        dlnp.setHpr(0, -60, 0)
        self.render.setLight(dlnp)

        alight = AmbientLight('alight')
        alight.setColor((0.3, 0.3, 0.3, 1))
        alnp = self.render.attachNewNode(alight)
        self.render.setLight(alnp)

        self.c_traveler = CollisionTraverser()
        self.c_queue = CollisionHandlerQueue()

        car_c_node = CollisionNode('carRay')
        self.car_ray = CollisionRay(0, 0, 2.0, 0, 0, -1)
        car_c_node.addSolid(self.car_ray)

        car_c_node.setFromCollideMask(CollideMask.bit(1))
        car_c_node.setIntoCollideMask(CollideMask.allOff())

        self.car_ray_np = self.player.model.attachNewNode(car_c_node)
        self.c_traveler.addCollider(self.car_ray_np, self.c_queue)

        self.init_camera()
        self.init_input()

        self.taskMgr.add(self.game_loop, "GameLoopTask")

    def init_camera(self):
        self.disableMouse()
        self.camera.reparentTo(self.render)

    def init_input(self):
        self.key_map = {"forward": False, "backward": False, "left": False, "right": False, "rmb": False}

        self.accept("mouse3", self.set_rmb, [True])
        self.accept("mouse3-up", self.set_rmb, [False])

        self.accept("escape", sys.exit)

    def set_rmb(self, value):
        self.key_map["rmb"] = value
        props = WindowProperties()
        if value:
            props.setCursorHidden(True)
            props.setMouseMode(WindowProperties.M_relative)
            self.player.camera_heading = self.player.model.getH()
            self.player.camera_pitch = 15.0
        else:
            props.setCursorHidden(False)
            props.setMouseMode(WindowProperties.M_absolute)
        self.win.requestProperties(props)

    def set_key(self, key, value):
        self.key_map[key] = value

    def ground_collision(self):
        self.c_traveler.traverse(self.render)

        if self.c_queue.getNumEntries() > 0:
            self.c_queue.sortEntries()
            entry = self.c_queue.getEntry(0)
            ground_z = entry.getSurfacePoint(self.render).getZ()
            self.player.model.setZ(ground_z)


    def update_camera(self, dt):
        import math
        pos = self.player.get_pos()

        cam_dist = 14.0
        cam_height = 3.5

        if self.key_map["rmb"]:
            heading_rad = math.radians(self.player.camera_heading)
            pitch_rad = math.radians(self.player.camera_pitch)

            cam_x = pos.getX() - cam_dist * math.sin(heading_rad) * math.cos(pitch_rad)
            cam_y = pos.getY() - cam_dist * math.cos(heading_rad) * math.cos(pitch_rad)
            cam_z = pos.getZ() + cam_dist * math.sin(pitch_rad) + 1.0
        else:
            vel = self.player.velocity_vec
            car_heading = self.player.model.getH()

            target_drift_angle = 0.0
            if vel.length() > 2.0:
                vel_heading = math.degrees(math.atan2(-vel.getX(), vel.getY()))
                drift_error = (vel_heading - car_heading + 180) % 360 - 180

                if abs(drift_error) < 60.0:
                    target_drift_angle = drift_error * 0.6

            self.camera_drift_offset += (target_drift_angle - self.camera_drift_offset) * 4.0 * dt

            heading_rad = math.radians(car_heading + self.camera_drift_offset)

            cam_x = pos.getX() + cam_dist * math.sin(heading_rad)
            cam_y = pos.getY() - cam_dist * math.cos(heading_rad)
            cam_z = pos.getZ() + cam_height

        self.camera.setPos(cam_x, cam_y, cam_z)
        target = Vec3(pos.getX(), pos.getY(), pos.getZ() + 1)
        self.camera.lookAt(target, Vec3(0, 0, 1))


    def game_loop(self, task):
        dt = self.clock.getDt()

        is_down = self.mouseWatcherNode.is_button_down
        self.key_map["forward"] = is_down(KeyboardButton.ascii_key('w')) or is_down(KeyboardButton.up())
        self.key_map["backward"] = is_down(KeyboardButton.ascii_key('s')) or is_down(KeyboardButton.down())
        self.key_map["left"] = is_down(KeyboardButton.ascii_key('a')) or is_down(KeyboardButton.left())
        self.key_map["right"] = is_down(KeyboardButton.ascii_key('d')) or is_down(KeyboardButton.right())

        self.player.movement(self.key_map, dt)
        self.player.mouse_look(self.key_map, dt)
        self.ground_collision()
        self.update_camera(dt)

        return task.cont
