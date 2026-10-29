import os
import sys
from direct.showbase.ShowBase import ShowBase
from panda3d.core import WindowProperties, Vec3, ClockObject, Filename, getModelPath
from panda3d.core import CollisionTraverser, CollisionNode, CollisionRay, CollisionHandlerQueue, CollideMask
import simplepbr

from character import Character
from terrain import Terrain


class GameMechanics(ShowBase):
    def __init__(self):
        super().__init__()

        project_dir = os.path.dirname(os.path.abspath(__file__))
        vfs_path = Filename.from_os_specific(project_dir).getFullpath()
        getModelPath().append_path(vfs_path)

        simplepbr.init()

        self.clock = ClockObject.getGlobalClock()

        self.terrain = Terrain(self)
        self.player = Character(self, Vec3(0, 0, 10))

        self.c_traveler = CollisionTraverser()
        self.c_queue = CollisionHandlerQueue()

        car_c_node = CollisionNode('carRay')
        self.car_ray = CollisionRay(0, 0, 1.0, 0, 0, -1)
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
        self.camera.reparentTo(self.player.model)
        self.camera.setPos(0, -25, 8)

        """props = WindowProperties()
        props.setCursorHidden(True)
        props.setMouseMode(WindowProperties.M_relative)
        self.win.requestProperties(props)"""

        self.camera.setHpr(0, -15, 0)

    def init_input(self):
        self.key_map = {"forward": False, "backward": False, "left": False, "right": False}
        self.accept("w", self.set_key, ["forward", True])
        self.accept("w-up", self.set_key, ["forward", False])
        self.accept("s", self.set_key, ["backward", True])
        self.accept("s-up", self.set_key, ["backward", False])
        self.accept("a", self.set_key, ["left", True])
        self.accept("a-up", self.set_key, ["left", False])
        self.accept("d", self.set_key, ["right", True])
        self.accept("d-up", self.set_key, ["right", False])
        self.accept("escape", sys.exit)

    def set_key(self, key, value):
        self.key_map[key] = value

    def handle_ground_collision(self):
        self.c_traveler.traverse(self.render)

        if self.c_queue.getNumEntries() > 0:
            self.c_queue.sortEntries()
            entry = self.c_queue.getEntry(0)
            ground_z = entry.getSurfacePoint(self.render).getZ()
            self.player.model.setZ(ground_z)

    def game_loop(self, task):
        dt = self.clock.getDt()

        self.player.handle_movement(self.key_map, dt)
        self.player.handle_mouse_look(dt)
        self.handle_ground_collision()

        return task.cont

