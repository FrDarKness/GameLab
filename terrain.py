from panda3d.core import CollideMask
import sys


class Terrain:
    def __init__(self, base):
        self.base = base
        try:
            self.map = self.base.loader.loadModel("Map.egg")
            self.map.setScale(1, 1, 1)
            self.map.setPos(0, 0, 0)
        except OSError:
            print("Модель карты 'Map.egg' не найдена. Загружаю стандартный террайн...")
            self.map = self.base.loader.loadModel("models/environment")
            self.map.setScale(0.25, 0.25, 0.25)
            self.map.setPos(-8, 42, 0)

        self.map.reparentTo(self.base.render)

        self.map.setCollideMask(CollideMask.bit(1))





