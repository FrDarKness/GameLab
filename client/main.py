import os
import sys
from panda3d.core import loadPrcFileData



loadPrcFileData("GameLab", "coordinate-system z-up-right")



if sys.platform.startswith("linux") and os.environ.get("WAYLAND_DISPLAY"):
    os.environ["XMODIFIERS"] = "@im=none"

from client.game.gameMechanics import GameMechanics

if __name__ == '__main__':
    game = GameMechanics()
    game.run()

