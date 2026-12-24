from panda3d.core import CollideMask
import sys


class Map:
    def __init__(self, base):
        self.base = base
        try:
            self.map = self.base.loader.loadModel("models/map/Map.glb")
            # The GLB track is authored in an XZ plane with glTF Y as its up axis.
            # Lay that plane onto Panda3D's XY driving plane (Z up) before physics
            # and the minimap read its vertices.
            self.map.setP(-90)
            self.map.setScale(2, 2, 2)
            self.map.setPos(0, 0, 0)

        except OSError:
            print("Модель карты не найдена")
            sys.exit(1)

        self.map.reparentTo(self.base.render)

        self.map.setCollideMask(CollideMask.bit(1))
