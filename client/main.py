import os
import sys

# Panda3D's XWayland window can miss keyboard events routed through an IM module.
# This game only needs direct key input and numeric room entry, so disable XIM here.
if sys.platform.startswith("linux") and os.environ.get("WAYLAND_DISPLAY"):
    os.environ["XMODIFIERS"] = "@im=none"

from client.game.gameMechanics import GameMechanics

if __name__ == '__main__':
    game = GameMechanics()
    game.run()

