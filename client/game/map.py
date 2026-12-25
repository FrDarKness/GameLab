from panda3d.core import CollideMask
import sys


class Map:
    def __init__(self, base):
        self.base = base
        try:
            self.map = self.base.loader.loadModel("models/map/Map.glb")
            self.map.setScale(1.9, 1.9, 1.9)
            self.map.setPos(0, 0, 0)

            self.terrain_vis = self.base.loader.loadModel("models/map/Terrain.glb")
            self.terrain_vis.setScale(1.9, 1.9, 1.9)
            self.terrain_vis.reparentTo(self.base.render)

            self.terrain_col = self.base.loader.loadModel("models/map/Terrain_Col.glb")
            self.terrain_col.setScale(1.9, 1.9, 1.9)
            self.terrain_col.reparentTo(self.base.render)
            self.terrain_col.setCollideMask(CollideMask.bit(1))
            self.terrain_col.hide()

            self.terrain_vis.setPos(0, 0, 1.4)
            self.terrain_col.setPos(0, 0, 1.4)

        except OSError:
            print("Модель карты не найдена")
            sys.exit(1)

        self.map.reparentTo(self.base.render)
        self.map.setCollideMask(CollideMask.bit(1))

