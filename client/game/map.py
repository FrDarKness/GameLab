from panda3d.core import CollideMask
import sys


class Map:
    def __init__(self, base):
        self.base = base
        try:
            self.map = self.base.loader.loadModel("models/map/Map.glb")
            # Map.glb is already authored on Panda3D's XY driving plane with
            # its road surface at Z=2. Rotating it here stands the whole track up.
            self.map.setScale(2, 2, 2)
            if sys.platform == "win32":
                # Windows GLB loading in the host build reports the track on its
                # side; convert its plane to the game's XY road plane there only.
                self.map.setP(-90)
            self.map.setPos(0, 0, 0)

        except OSError:
            print("Модель карты не найдена")
            sys.exit(1)

        self.map.reparentTo(self.base.render)

        self.map.setCollideMask(CollideMask.bit(1))
