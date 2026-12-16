from panda3d.core import CollideMask
import sys


class Map:
    """Load the static track model and mark it as a ground-collision surface."""

    def __init__(self, base):
        self.base = base
        try:
            self.map = self.base.loader.loadModel("models/map/Map.glb")
            self.map.setScale(1, 1, 1)
            self.map.setPos(0, 0, 0)

        except OSError:
            print("Модель карты не найдена")
            sys.exit(1)

        self.map.reparentTo(self.base.render)

        self.map.setCollideMask(CollideMask.bit(1))
