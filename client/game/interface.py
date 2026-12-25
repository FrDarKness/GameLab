import os
import re
import math
import logging
from queue import Empty, Queue
from typing import Any
from urllib.parse import urlsplit
from .abilities import AbilitySystem
from direct.gui import DirectGuiGlobals as DGG
from .musicPlayer import MusicPlayer

from direct.gui.DirectGui import DirectButton, DirectEntry, DirectFrame, DirectLabel, OnscreenText
from panda3d.core import (
    Geom,
    GeomNode,
    GeomTriangles,
    GeomVertexData,
    GeomVertexFormat,
    GeomVertexReader,
    GeomVertexWriter,
    LineSegs,
    TextNode,
    TransparencyAttrib,
    Vec3
)

from client.network import AccountAuthClient, ConnectionStatus, NetworkClient
from shared.track_constants import RACE_START_CENTER, TRACK_ROUTE_CHECKPOINTS

logger = logging.getLogger(__name__)
TOTAL_RACE_LAPS = 3


# noinspection PyArgumentList
class Interface:
    _ROOM_DIGITS = frozenset("0123456789")

    def __init__(self, game: Any) -> None:
        self.game = game
        self.network: NetworkClient | None = None
        self.room_id: str | None = None
        self.player_id: str | None = None
        self.room_ready = False
        self.race_started = False
        self.race_ready_sent = False
        self.race_over = False
        self._action_pending: str | None = None
        self._first_message: dict[str, str] = {}
        self._game_events: Queue[dict[str, Any]] = Queue()
        self._pending_room_keys: list[str] = []
        self._pending_room_snapshot: tuple[str, int] | None = None
        # Public nickname/win snapshots arrive as room events and are rendered here.
        self._leaderboard_profiles: dict[str, tuple[str, int | None]] = {}
        self._last_room_text = ""
        self._last_room_cursor = 0
        self._closed = False
        self._endpoint = os.getenv("GAMELAB_WS_URL", "ws://127.0.0.1:8000/ws/rooms")
        self._access_token: str | None = None
        self._auth_results: Queue[dict[str, Any]] = Queue()
        self._auth_client = AccountAuthClient(
            self._derive_api_base(self._endpoint), self._auth_results
        )
        self._pending_auth_endpoint = self._endpoint

        self.frame = DirectFrame(
            parent=game.aspect2d,
            frameColor=(0.025, 0.045, 0.075, 0.94),
            frameSize=(-0.82, 0.82, -0.72, 0.72),
        )
        self.title = self._label("MULTIPLAYER", 0.48, scale=0.09)
        self.status = self._label("Choose an option", 0.23, scale=0.047)
        self.room_label = self._label("", 0.05, scale=0.06)

        # Account credentials are entered in-game; the returned JWT stays in memory.
        self.auth_login_entry = DirectEntry(
            parent=self.frame,
            initialText="",
            scale=0.065,
            width=14,
            numLines=1,
            focus=0,
            frameColor=(0.12, 0.16, 0.22, 1),
            text_fg=(1, 1, 1, 1),
            pos=(-0.40, 0, -0.22),
        )
        self.auth_password_entry = DirectEntry(
            parent=self.frame,
            initialText="",
            scale=0.065,
            width=14,
            numLines=1,
            focus=0,
            obscured=1,
            frameColor=(0.12, 0.16, 0.22, 1),
            text_fg=(1, 1, 1, 1),
            pos=(-0.40, 0, -0.45),
        )
        self.auth_server_entry = DirectEntry(
            parent=self.frame,
            # Keep protocol and route out of the input; the client adds them on submit.
            initialText=self._display_server_address(self._endpoint),
            scale=0.042,
            width=30,
            numLines=1,
            focus=0,
            frameColor=(0.12, 0.16, 0.22, 1),
            text_fg=(1, 1, 1, 1),
            pos=(-0.63, 0, 0.02),
        )
        self.auth_server_label = DirectLabel(
            parent=self.frame,
            text="SERVER IP:PORT",
            text_scale=0.026,
            text_fg=(0.72, 0.82, 0.94, 1),
            frameColor=(0, 0, 0, 0),
            pos=(0, 0, 0.13),
        )
        self.auth_login_label = DirectLabel(
            parent=self.frame,
            text="LOGIN",
            text_scale=0.026,
            text_fg=(0.72, 0.82, 0.94, 1),
            frameColor=(0, 0, 0, 0),
            pos=(-0.63, 0, -0.22),
        )
        self.auth_password_label = DirectLabel(
            parent=self.frame,
            text="PASSWORD",
            text_scale=0.026,
            text_fg=(0.72, 0.82, 0.94, 1),
            frameColor=(0, 0, 0, 0),
            pos=(-0.63, 0, -0.45),
        )
        self.auth_login_button = self._button("LOG IN", -0.34, self.login_account)
        self.auth_register_button = self._button(
            "CREATE ACCOUNT", -0.34, self.register_account
        )
        for button, x, label in (
            (self.auth_login_button, -0.37, "LOG IN"),
            (self.auth_register_button, 0.37, "CREATE ACCOUNT"),
        ):
            button["text"] = label
            button["frameSize"] = (-0.34, 0.34, -0.075, 0.075)
            button["text_scale"] = 0.038
            button.setPos(x, 0, -0.61)

        self.single_button = self._button("SINGLE PLAYER", -0.28, self.start_single_player)
        self.multiplayer_button = self._button("MULTIPLAYER", -0.48, self.show_multiplayer)
        self.create_button = self._button("CREATE ROOM", -0.12, self.create_room)
        self.create_button.setPos(-0.38, 0, 0.0)
        self.create_button.setScale(0.75)
        self.room_entry = DirectEntry(
            parent=self.frame,
            initialText="",
            scale=0.07,
            width=5,
            numLines=1,
            focus=0,
            frameColor=(0.12, 0.16, 0.22, 1),
            text_fg=(1, 1, 1, 1),
            cursorKeys=1,
            focusInCommand=self._on_room_entry_focus,
            focusOutCommand=self._on_room_entry_blur,
            pos=(-0.38, 0, -0.18),
        )
        self.room_entry.guiItem.setMaxChars(5)
        self.room_entry.accept(
            self.room_entry.guiItem.getTypeEvent(), self._on_room_entry_type
        )
        self.join_button = self._button("JOIN ROOM", -0.43, self.join_room)
        self.join_button.setPos(-0.38, 0, -0.38)
        self.join_button.setScale(0.75)
        self.leave_button = self._button("LEAVE ROOM", -0.43, self.leave_room)
        self.back_button = self._button("BACK", -0.60, self.show_main_menu)
        self.back_button.setPos(-0.38, 0, -0.60)
        self.back_button.setScale(0.75)
        self.keypad_buttons: list[DirectButton] = []
        keypad_layout = (
            ("1", 0.10, 0.0), ("2", 0.38, 0.0), ("3", 0.66, 0.0),
            ("4", 0.10, -0.15), ("5", 0.38, -0.15), ("6", 0.66, -0.15),
            ("7", 0.10, -0.30), ("8", 0.38, -0.30), ("9", 0.66, -0.30),
            ("DEL", 0.10, -0.45), ("0", 0.38, -0.45), ("CLR", 0.66, -0.45),
        )
        for label, x, y in keypad_layout:
            if label == "DEL":
                command, extra_args = self.delete_room_digit, []
            elif label == "CLR":
                command, extra_args = self.clear_room_digits, []
            else:
                command, extra_args = self.append_room_digit, [label]
            key_button = DirectButton(
                parent=self.frame,
                text=label,
                text_scale=0.05,
                text_fg=(1, 1, 1, 1),
                frameColor=(0.10, 0.38, 0.62, 1),
                frameSize=(-0.11, 0.11, -0.055, 0.055),
                command=command,
                extraArgs=extra_args,
                pos=(x, 0, y),
            )
            key_button.hide()
            self.keypad_buttons.append(key_button)
        self.race_status = DirectLabel(
            parent=game.aspect2d,
            text="READY",
            text_fg=(0.5, 1.0, 0.65, 1),
            text_scale=0.045,
            frameColor=(0.28, 0.30, 0.33, 0.92),
            pos=(-0.92, 0, 0.78),
        )
        self.race_leave_button = DirectButton(
            parent=game.aspect2d,
            text="LEAVE ROOM",
            text_scale=0.042,
            text_fg=(1, 1, 1, 1),
            frameColor=(0.48, 0.12, 0.12, 0.95),
            frameSize=(-0.48, 0.48, -0.07, 0.07),
            command=self.leave_room,
            pos=(0.82, 0, 0.9),
        )
        self.race_ready_button = DirectButton(
            parent=game.aspect2d,
            text="READY TO RACE",
            text_scale=0.038,
            text_fg=(1, 1, 1, 1),
            frameColor=(0.12, 0.42, 0.2, 0.95),
            frameSize=(-0.42, 0.42, -0.07, 0.07),
            command=self.send_ready,
            pos=(0.0, 0, 0.9),
        )
        # A separate centered result panel keeps the winner and exit action clear.
        self.race_result_frame = DirectFrame(
            parent=game.aspect2d,
            frameColor=(0.025, 0.045, 0.075, 0.96),
            frameSize=(-0.72, 0.72, -0.32, 0.32),
            pos=(0, 0, 0.08),
        )
        self.race_result_title = DirectLabel(
            parent=self.race_result_frame,
            text="ГОНКА ЗАВЕРШЕНА",
            text_fg=(1.0, 0.92, 0.35, 1.0),
            text_scale=0.075,
            frameColor=(0, 0, 0, 0),
            pos=(0, 0, 0.13),
        )
        self.race_result_detail = DirectLabel(
            parent=self.race_result_frame,
            text="",
            text_fg=(1, 1, 1, 1),
            text_scale=0.04,
            frameColor=(0, 0, 0, 0),
            pos=(0, 0, -0.015),
        )
        self.race_result_exit = DirectButton(
            parent=self.race_result_frame,
            text="ВЫЙТИ ИЗ ГОНКИ",
            text_scale=0.036,
            text_fg=(1, 1, 1, 1),
            frameColor=(0.48, 0.12, 0.12, 0.98),
            frameSize=(-0.32, 0.32, -0.07, 0.07),
            command=self.leave_room,
            pos=(0, 0, -0.19),
        )
        self.race_result_frame.hide()
        # Use the same attribute name throughout the UI lifecycle so layout and
        # playback updates target this player instance.
        self.music_player = MusicPlayer(game)
        self.race_status.hide()
        self.race_leave_button.hide()
        self.race_ready_button.hide()
        self.race_result_frame.hide()

        self.ability_system = AbilitySystem()
        self._build_ability_ui()

        self._build_dashboard()
        self._build_minimap()
        self.score_label = DirectLabel(
            parent=game.aspect2d,
            text=f"LAPS: 0/{TOTAL_RACE_LAPS}",
            text_fg=(1.0, 0.88, 0.25, 1.0),
            text_scale=0.052,
            frameColor=(0.28, 0.30, 0.33, 0.92),
            frameSize=(-0.26, 0.26, -0.025, 0.045),
            pos=(-0.98, 0, 0.84),
        )
        self.score_label.hide()
        self._build_leaderboard()
        self._set_dashboard_visible(False)

        if self.game.win is not None and self.game.win.hasSize():
            w, h = self.game.win.getXSize(), self.game.win.getYSize()
            if h > 0:
                self.update_layout(w / float(h))

        # Let players enter the offline mode without creating an account first.
        self._show_main_menu()

    def update_layout(self, aspect_ratio: float) -> None:
        edge_x = max(1.0, aspect_ratio)

        if hasattr(self, "music_player"):
            # Keep the music controls centered above the race HUD.
            self.music_player.set_pos(0.0, 0.91)

        if hasattr(self, "dashboard_root"):
            self.dashboard_root.setPos(edge_x - 0.41, 0, -0.66)
        if hasattr(self, "leaderboard_panel"):
            # Leave a clear strip under the top-right room-exit button.
            self.leaderboard_panel.setPos(edge_x - 0.47, 0, 0.60)

        if hasattr(self, "minimap_root"):
            self.minimap_root.setPos(-edge_x + 0.35, 0, -0.66)

        if hasattr(self, "score_label"):
            self.score_label.setPos(-edge_x + 0.35, 0, 0.84)

        if hasattr(self, "race_status"):
            self.race_status.setPos(-edge_x + 0.41, 0, 0.76)

        if hasattr(self, "race_leave_button"):
            self.race_leave_button.setPos(edge_x - 0.51, 0, 0.90)

    @staticmethod
    def _create_circle_geom(radius: float, segments: int = 48, color=(1, 1, 1, 1)) -> GeomNode:
        vformat = GeomVertexFormat.getV3c4()
        vdata = GeomVertexData("circle", vformat, Geom.UHStatic)
        vdata.setNumRows(segments + 1)

        vertex = GeomVertexWriter(vdata, "vertex")
        col_writer = GeomVertexWriter(vdata, "color")

        vertex.addData3(0, 0, 0)
        col_writer.addData4(*color)

        for i in range(segments):
            angle = 2.0 * math.pi * i / segments
            vertex.addData3(radius * math.cos(angle), 0, radius * math.sin(angle))
            col_writer.addData4(*color)

        tris = GeomTriangles(Geom.UHStatic)
        for i in range(segments):
            next_i = 1 if i + 1 == segments else i + 2
            tris.addVertices(0, i + 1, next_i)

        geom = Geom(vdata)
        geom.addPrimitive(tris)
        node = GeomNode("circle_node")
        node.addGeom(geom)
        return node

    @staticmethod
    def _create_rect_geom(x0: float, x1: float, z0: float, z1: float, color=(1, 1, 1, 1)) -> GeomNode:
        vformat = GeomVertexFormat.getV3c4()
        vdata = GeomVertexData("rect", vformat, Geom.UHStatic)
        vdata.setNumRows(4)

        vertex = GeomVertexWriter(vdata, "vertex")
        col_writer = GeomVertexWriter(vdata, "color")

        for x, z in ((x0, z0), (x1, z0), (x1, z1), (x0, z1)):
            vertex.addData3(x, 0, z)
            col_writer.addData4(*color)

        tris = GeomTriangles(Geom.UHStatic)
        tris.addVertices(0, 1, 2)
        tris.addVertices(0, 2, 3)

        geom = Geom(vdata)
        geom.addPrimitive(tris)
        node = GeomNode("rect_node")
        node.addGeom(geom)
        return node

    @staticmethod
    def _create_arrow_geom(size: float, color=(1, 1, 1, 1)) -> GeomNode:
        vformat = GeomVertexFormat.getV3c4()
        vdata = GeomVertexData("arrow", vformat, Geom.UHStatic)
        vdata.setNumRows(4)

        vertex = GeomVertexWriter(vdata, "vertex")
        col_writer = GeomVertexWriter(vdata, "color")

        points = (
            (0.0, size * 1.25),
            (-size * 0.85, -size * 0.95),
            (0.0, -size * 0.45),
            (size * 0.85, -size * 0.95),
        )
        for x, z in points:
            vertex.addData3(x, 0, z)
            col_writer.addData4(*color)

        tris = GeomTriangles(Geom.UHStatic)
        tris.addVertices(0, 1, 2)
        tris.addVertices(0, 2, 3)

        geom = Geom(vdata)
        geom.addPrimitive(tris)
        node = GeomNode("arrow_node")
        node.addGeom(geom)
        return node

    @staticmethod
    def _point_in_triangle(
            px: float, py: float,
            a: tuple[float, float],
            b: tuple[float, float],
            c: tuple[float, float],
    ) -> bool:
        v0x, v0y = c[0] - a[0], c[1] - a[1]
        v1x, v1y = b[0] - a[0], b[1] - a[1]
        v2x, v2y = px - a[0], py - a[1]

        dot00 = v0x * v0x + v0y * v0y
        dot01 = v0x * v1x + v0y * v1y
        dot02 = v0x * v2x + v0y * v2y
        dot11 = v1x * v1x + v1y * v1y
        dot12 = v1x * v2x + v1y * v2y

        denom = dot00 * dot11 - dot01 * dot01
        if abs(denom) < 1e-9:
            return False
        inv_denom = 1.0 / denom
        u = (dot11 * dot02 - dot01 * dot12) * inv_denom
        v = (dot00 * dot12 - dot01 * dot02) * inv_denom
        return (u >= -0.05) and (v >= -0.05) and (u + v <= 1.05)

    def is_on_track(self, world_x: float, world_y: float) -> bool:
        if not getattr(self, "_road_grid", None):
            return True
        cell_size = self._road_grid_cell
        gx = int(math.floor(world_x / cell_size))
        gy = int(math.floor(world_y / cell_size))
        candidates = self._road_grid.get((gx, gy))
        if not candidates:
            return False
        for a, b, c in candidates:
            if self._point_in_triangle(world_x, world_y, a, b, c):
                return True
        return False

    def _build_dashboard(self) -> None:
        self.dashboard_root = self.game.aspect2d.attachNewNode("dashboard_root")
        self.dashboard_root.setTransparency(TransparencyAttrib.MAlpha)
        self.dashboard_root.setPos(0.92, 0, -0.66)

        dial_x, dial_z = 0.0, 0.0
        dial_radius = 0.25

        outer_ring = self.dashboard_root.attachNewNode(
            self._create_circle_geom(dial_radius + 0.018, 64, (0.32, 0.36, 0.42, 0.96))
        )
        outer_ring.setPos(dial_x, 0, dial_z)

        inner_rim = self.dashboard_root.attachNewNode(
            self._create_circle_geom(dial_radius + 0.006, 64, (0.12, 0.14, 0.18, 0.98))
        )
        inner_rim.setPos(dial_x, 0, dial_z)

        dial_bg = self.dashboard_root.attachNewNode(
            self._create_circle_geom(dial_radius, 64, (0.04, 0.055, 0.08, 0.94))
        )
        dial_bg.setPos(dial_x, 0, dial_z)

        self._speed_start_deg = 225.0
        self._speed_end_deg = -45.0
        self._speed_max_dial = 140.0

        ticks = LineSegs("speed_ticks")
        for speed_val in range(0, 141, 5):
            ratio = speed_val / self._speed_max_dial
            angle_deg = self._speed_start_deg + ratio * (self._speed_end_deg - self._speed_start_deg)
            rad = math.radians(angle_deg)

            is_major = (speed_val % 20 == 0)
            is_medium = (speed_val % 10 == 0)

            if speed_val >= 120:
                ticks.setColor(0.95, 0.22, 0.22, 1.0)
            else:
                ticks.setColor(0.88, 0.92, 0.98, 0.95)

            if is_major:
                ticks.setThickness(2.6)
                r_in = dial_radius * 0.76
            elif is_medium:
                ticks.setThickness(1.8)
                r_in = dial_radius * 0.82
            else:
                ticks.setThickness(1.1)
                r_in = dial_radius * 0.87

            r_out = dial_radius * 0.93
            ticks.moveTo(dial_x + r_in * math.cos(rad), 0, dial_z + r_in * math.sin(rad))
            ticks.drawTo(dial_x + r_out * math.cos(rad), 0, dial_z + r_out * math.sin(rad))

            if is_major:
                r_text = dial_radius * 0.61
                tx = dial_x + r_text * math.cos(rad)
                tz = dial_z + r_text * math.sin(rad) - 0.01
                OnscreenText(
                    text=str(speed_val),
                    parent=self.dashboard_root,
                    pos=(tx, tz),
                    scale=0.025,
                    fg=(0.95, 0.28, 0.28, 1.0) if speed_val >= 120 else (0.9, 0.95, 1.0, 0.95),
                    align=TextNode.ACenter,
                )

        self.dashboard_root.attachNewNode(ticks.create())

        OnscreenText(text="km/h",
                     parent=self.dashboard_root,
                     pos=(dial_x, dial_z + 0.065),
                     scale=0.022,
                     fg=(0.6, 0.68, 0.78, 0.9),
                     align=TextNode.ACenter,
                     )

        self.digital_speed_label = DirectLabel(
            parent=self.dashboard_root,
            text="0",
            text_scale=0.036,
            text_fg=(0.95, 0.98, 1.0, 1.0),
            frameColor=(0.08, 0.11, 0.16, 0.95),
            frameSize=(-0.055, 0.055, -0.014, 0.026),
            pos=(dial_x, 0, dial_z - 0.115),
        )

        self.gear_label = DirectLabel(
            parent=self.dashboard_root,
            text="N",
            text_scale=0.032,
            text_fg=(0.45, 0.92, 1.0, 1.0),
            frameColor=(0.08, 0.11, 0.16, 0.95),
            frameSize=(-0.042, 0.042, -0.012, 0.024),
            pos=(dial_x, 0, dial_z - 0.175),
        )

        self.speed_needle = self.dashboard_root.attachNewNode("speed_needle")
        self.speed_needle.setPos(dial_x, 0, dial_z)

        needle_segs = LineSegs("needle_line")
        needle_segs.setThickness(3.4)
        needle_segs.setColor(0.96, 0.18, 0.18, 1.0)
        needle_segs.moveTo(-0.025, 0, 0)
        needle_segs.drawTo(dial_radius * 0.85, 0, 0)
        self.speed_needle.attachNewNode(needle_segs.create())
        self.speed_needle.setR(-self._speed_start_deg)

        needle_cap_outer = self.dashboard_root.attachNewNode(
            self._create_circle_geom(0.024, 24, (0.28, 0.32, 0.38, 1.0))
        )
        needle_cap_outer.setPos(dial_x, 0, dial_z)
        needle_cap_inner = self.dashboard_root.attachNewNode(
            self._create_circle_geom(0.014, 24, (0.08, 0.10, 0.13, 1.0))
        )
        needle_cap_inner.setPos(dial_x, 0, dial_z)

        btn_x, btn_z = -0.135, -0.135
        btn_radius = 0.036

        btn_bezel = self.dashboard_root.attachNewNode(
            self._create_circle_geom(btn_radius + 0.007, 32, (0.35, 0.40, 0.46, 1.0))
        )
        btn_bezel.setPos(btn_x, 0, btn_z)

        self.engine_button = DirectButton(
            parent=self.dashboard_root,
            text="",
            relief=None,
            frameSize=(-btn_radius, btn_radius, -btn_radius, btn_radius),
            command=self.game.toggle_car_engine,
            pos=(btn_x, 0, btn_z),
        )
        self.engine_circle_np = self.engine_button.attachNewNode(
            self._create_circle_geom(btn_radius, 32, (1, 1, 1, 1))
        )
        self.engine_circle_np.setColorScale(0.85, 0.15, 0.15, 1.0)

        OnscreenText(
            text="L",
            parent=self.dashboard_root,
            pos=(btn_x, btn_z - 0.056),
            scale=0.019,
            fg=(0.75, 0.80, 0.88, 0.9),
            align=TextNode.ACenter,
        )

        therm_x = 0.315
        therm_bottom_z = -0.165
        therm_height = 0.34
        therm_top_z = therm_bottom_z + therm_height
        tube_half_w = 0.014
        bulb_radius = 0.030

        frame_bg = self.dashboard_root.attachNewNode(
            self._create_rect_geom(
                therm_x - tube_half_w - 0.007,
                therm_x + tube_half_w + 0.007,
                therm_bottom_z,
                therm_top_z + 0.007,
                (0.32, 0.36, 0.42, 0.95),
            )
        )
        frame_bg.setPos(0, 0, 0)

        bulb_outer = self.dashboard_root.attachNewNode(
            self._create_circle_geom(bulb_radius + 0.007, 32, (0.32, 0.36, 0.42, 0.95))
        )
        bulb_outer.setPos(therm_x, 0, therm_bottom_z)

        tube_inner = self.dashboard_root.attachNewNode(
            self._create_rect_geom(
                therm_x - tube_half_w,
                therm_x + tube_half_w,
                therm_bottom_z,
                therm_top_z,
                (0.05, 0.07, 0.10, 0.96),
            )
        )
        tube_inner.setPos(0, 0, 0)

        self.therm_bulb_np = self.dashboard_root.attachNewNode(
            self._create_circle_geom(bulb_radius, 32, (1, 1, 1, 1))
        )
        self.therm_bulb_np.setPos(therm_x, 0, therm_bottom_z)
        self.therm_bulb_np.setColorScale(0.18, 0.72, 0.35, 1.0)

        self._therm_bar_max_h = therm_height - 0.01
        self.therm_fill_np = self.dashboard_root.attachNewNode(
            self._create_rect_geom(
                -tube_half_w + 0.003,
                tube_half_w - 0.003,
                0.0,
                self._therm_bar_max_h,
                (1, 1, 1, 1),
            )
        )
        self.therm_fill_np.setPos(therm_x, 0, therm_bottom_z)
        self.therm_fill_np.setSz(0.01)
        self.therm_fill_np.setColorScale(0.18, 0.72, 0.35, 1.0)

        therm_ticks = LineSegs("therm_ticks")
        therm_ticks.setThickness(1.5)
        for step in range(1, 6):
            tz = therm_bottom_z + (self._therm_bar_max_h * step / 5.0)
            if step == 5:
                therm_ticks.setColor(0.95, 0.22, 0.22, 1.0)
            else:
                therm_ticks.setColor(0.85, 0.90, 0.96, 0.9)
            therm_ticks.moveTo(therm_x + tube_half_w + 0.002, 0, tz)
            therm_ticks.drawTo(therm_x + tube_half_w + 0.016, 0, tz)
        self.dashboard_root.attachNewNode(therm_ticks.create())

        OnscreenText(
            text="H",
            parent=self.dashboard_root,
            pos=(therm_x, therm_top_z + 0.016),
            scale=0.023,
            fg=(0.95, 0.25, 0.25, 1.0),
            align=TextNode.ACenter,
        )
        OnscreenText(
            text="C",
            parent=self.dashboard_root,
            pos=(therm_x, therm_bottom_z - 0.054),
            scale=0.023,
            fg=(0.45, 0.75, 1.0, 1.0),
            align=TextNode.ACenter,
        )

    def _build_minimap(self) -> None:
        self.minimap_root = self.game.aspect2d.attachNewNode("minimap_root")
        self.minimap_root.setTransparency(TransparencyAttrib.MAlpha)
        self.minimap_root.setPos(-0.98, 0, -0.66)

        self._minimap_half_size = 0.25
        hs = self._minimap_half_size

        border_bg = self.minimap_root.attachNewNode(
            self._create_rect_geom(-hs - 0.014, hs + 0.014, -hs - 0.014, hs + 0.014, (0.32, 0.36, 0.42, 0.96))
        )
        border_bg.setPos(0, 0, 0)

        inner_bg = self.minimap_root.attachNewNode(
            self._create_rect_geom(-hs, hs, -hs, hs, (0.04, 0.06, 0.09, 0.94))
        )
        inner_bg.setPos(0, 0, 0)
        road_edges: list[tuple[float, float, float, float]] = []
        self._road_triangles: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]] = []
        all_x: list[float] = []
        all_y: list[float] = []

        for geom_np in self.game.terrain.map.findAllMatches("**/+GeomNode"):
            mat = geom_np.getMat(self.game.render)
            geom_node = geom_np.node()

            for g_idx in range(geom_node.getNumGeoms()):
                geom = geom_node.getGeom(g_idx)
                vdata = geom.getVertexData()
                vreader = GeomVertexReader(vdata, "vertex")

                verts_2d: list[tuple[float, float]] = []
                while not vreader.isAtEnd():
                    v = mat.xformPoint(vreader.getData3())
                    verts_2d.append((float(v.getX()), float(v.getY())))

                if len(verts_2d) <= 8:
                    continue

                for vx, vy in verts_2d:
                    all_x.append(vx)
                    all_y.append(vy)

                for p_idx in range(geom.getNumPrimitives()):
                    prim = geom.getPrimitive(p_idx).decompose()
                    for t_idx in range(prim.getNumPrimitives()):
                        s = prim.getPrimitiveStart(t_idx)
                        i0 = prim.getVertex(s)
                        i1 = prim.getVertex(s + 1)
                        i2 = prim.getVertex(s + 2)
                        p0, p1, p2 = verts_2d[i0], verts_2d[i1], verts_2d[i2]
                        self._road_triangles.append((p0, p1, p2))
                        road_edges.append((p0[0], p0[1], p1[0], p1[1]))
                        road_edges.append((p1[0], p1[1], p2[0], p2[1]))
                        road_edges.append((p2[0], p2[1], p0[0], p0[1]))

        self._road_grid_cell = 20.0
        self._road_grid: dict[
            tuple[int, int], list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]]] = {}
        cell_size = self._road_grid_cell
        for tri in self._road_triangles:
            (ax, ay), (bx, by), (cx, cy) = tri
            min_gx = int(math.floor(min(ax, bx, cx) / cell_size))
            max_gx = int(math.floor(max(ax, bx, cx) / cell_size))
            min_gy = int(math.floor(min(ay, by, cy) / cell_size))
            max_gy = int(math.floor(max(ay, by, cy) / cell_size))
            for gx in range(min_gx, max_gx + 1):
                for gy in range(min_gy, max_gy + 1):
                    self._road_grid.setdefault((gx, gy), []).append(tri)

        if all_x and all_y:
            self._map_min_x = min(all_x)
            self._map_max_x = max(all_x)
            self._map_min_y = min(all_y)
            self._map_max_y = max(all_y)
        else:
            b_min, b_max = self.game.terrain.map.getTightBounds()
            self._map_min_x, self._map_max_x = float(b_min.getX()), float(b_max.getX())
            self._map_min_y, self._map_max_y = float(b_min.getY()), float(b_max.getY())

        span_x = max(10.0, self._map_max_x - self._map_min_x)
        span_y = max(10.0, self._map_max_y - self._map_min_y)
        self._map_span = max(span_x, span_y) * 1.15
        self._map_center_x = (self._map_min_x + self._map_max_x) * 0.5
        self._map_center_y = (self._map_min_y + self._map_max_y) * 0.5

        road_lines = LineSegs("minimap_road")
        road_lines.setThickness(1.4)
        road_lines.setColor(0.65, 0.74, 0.85, 0.85)

        for x0, y0, x1, y1 in road_edges:
            mx0, mz0 = self._world_to_minimap(x0, y0)
            mx1, mz1 = self._world_to_minimap(x1, y1)
            road_lines.moveTo(mx0, 0, mz0)
            road_lines.drawTo(mx1, 0, mz1)

        self.minimap_root.attachNewNode(road_lines.create())

        self._remote_markers: dict[str, Any] = {}

        self.player_marker = self.minimap_root.attachNewNode(
            self._create_arrow_geom(0.022, (0.98, 0.22, 0.22, 1.0))
        )
        self.player_marker.setPos(0, 0, 0)

        fx, fz = self._world_to_minimap(*RACE_START_CENTER)
        self.finish_marker = self.minimap_root.attachNewNode(
            self._create_rect_geom(-0.007, 0.007, -0.012, 0.012, (1.0, 0.92, 0.20, 1.0))
        )
        self.finish_marker.setPos(fx, 0, fz)

        # Plot the exact server checkpoint centers so their route can be checked
        # directly against the drawn track before changing lap rules again.
        self._checkpoint_order = [name for name, _, _ in TRACK_ROUTE_CHECKPOINTS]
        self._minimap_checkpoint_markers: dict[str, Any] = {}
        self._completed_minimap_checkpoints: set[str] = set()
        for index, (name, world_x, world_y) in enumerate(TRACK_ROUTE_CHECKPOINTS, start=1):
            marker_x, marker_z = self._world_to_minimap(world_x, world_y)
            marker = self.minimap_root.attachNewNode(
                self._create_circle_geom(0.018, 20, (0.25, 0.75, 0.95, 1.0))
            )
            marker.setPos(marker_x, 0, marker_z)
            self._minimap_checkpoint_markers[name] = marker
            label_node = TextNode(f"minimap_checkpoint_label_{index}")
            label_node.setText(str(index))
            label_node.setAlign(TextNode.ACenter)
            label_node.setTextColor(0.03, 0.06, 0.10, 1.0)
            label_np = self.minimap_root.attachNewNode(label_node)
            label_np.setPos(marker_x, -0.002, marker_z - 0.006)
            label_np.setScale(0.018)
        self._set_minimap_next_checkpoint(self._checkpoint_order[0] if self._checkpoint_order else None)

        OnscreenText(
            text="MAP",
            parent=self.minimap_root,
            pos=(0.0, hs + 0.022),
            scale=0.022,
            fg=(0.75, 0.82, 0.90, 0.95),
            align=TextNode.ACenter,
        )

    def _world_to_minimap(self, world_x: float, world_y: float) -> tuple[float, float]:
        norm_x = (world_x - self._map_center_x) / (self._map_span * 0.5)
        norm_y = (world_y - self._map_center_y) / (self._map_span * 0.5)
        clamped_x = max(-0.94, min(0.94, norm_x)) * self._minimap_half_size
        clamped_z = max(-0.94, min(0.94, norm_y)) * self._minimap_half_size
        return clamped_x, clamped_z

    def _set_minimap_next_checkpoint(self, next_checkpoint: Any) -> None:
        """Color completed, next, and pending route points on the minimap."""
        for name, marker in self._minimap_checkpoint_markers.items():
            if name in self._completed_minimap_checkpoints:
                color = (0.2, 0.9, 0.4, 1.0)
            elif name == next_checkpoint:
                color = (1.0, 0.78, 0.12, 1.0)
            else:
                color = (0.2, 0.65, 0.85, 0.9)
            marker.setColorScale(*color)

    def _reset_minimap_checkpoint_progress(self, next_checkpoint: Any = None) -> None:
        """Start a fresh ordered checkpoint pass after race start or lap finish."""
        self._completed_minimap_checkpoints.clear()
        if next_checkpoint not in self._minimap_checkpoint_markers:
            next_checkpoint = self._checkpoint_order[0] if self._checkpoint_order else None
        self._set_minimap_next_checkpoint(next_checkpoint)

    def mark_minimap_checkpoint_passed(
        self, checkpoint_name: str, next_checkpoint: Any
    ) -> None:
        """Show a passed point on the minimap without adding a separate text label."""
        if checkpoint_name in self._minimap_checkpoint_markers:
            self._completed_minimap_checkpoints.add(checkpoint_name)
        self._set_minimap_next_checkpoint(next_checkpoint)

    def update_minimap(
            self,
            player_x: float,
            player_y: float,
            player_heading: float,
            remote_cars: dict[str, Any] | None = None,
    ) -> None:
        mx, mz = self._world_to_minimap(player_x, player_y)
        self.player_marker.setPos(mx, 0, mz)
        self.player_marker.setR(-player_heading)

        if remote_cars is None:
            return

        for pid in list(self._remote_markers.keys()):
            if pid not in remote_cars:
                self._remote_markers.pop(pid).removeNode()

        for pid, rcar in remote_cars.items():
            marker = self._remote_markers.get(pid)
            if marker is None:
                marker = self.minimap_root.attachNewNode(
                    self._create_circle_geom(0.013, 16, (0.25, 0.75, 1.0, 1.0))
                )
                self._remote_markers[pid] = marker
            rpos = rcar.node.getPos(self.game.render)
            rx, rz = self._world_to_minimap(rpos.getX(), rpos.getY())
            marker.setPos(rx, 0, rz)

    def _set_dashboard_visible(self, visible: bool) -> None:
        if visible:
            self.dashboard_root.show()
            self.minimap_root.show()
            self.ability_slot_frame.show()
            # Multiplayer uses race_status for its lap count; keep the solo
            # score label hidden there to avoid displaying the count twice.
            if self.room_ready or self.race_started:
                self.score_label.hide()
            else:
                self.score_label.show()
        else:
            self.dashboard_root.hide()
            self.minimap_root.hide()
            self.ability_slot_frame.hide()
            self.choice_overlay.hide()
            self.off_track_label.hide()
            self.score_label.hide()

    def _build_leaderboard(self) -> None:
        """Create the compact two-player win counter in the top-right HUD."""
        self.leaderboard_panel = DirectFrame(
            parent=self.game.aspect2d,
            frameColor=(0.025, 0.045, 0.075, 0.88),
            frameSize=(-0.44, 0.44, -0.16, 0.16),
            pos=(0, 0, 0.60),
        )
        DirectLabel(
            parent=self.leaderboard_panel,
            text="PLAYER WINS",
            text_scale=0.028,
            text_fg=(0.75, 0.86, 1.0, 1),
            frameColor=(0, 0, 0, 0),
            pos=(0, 0, 0.105),
        )
        self.leaderboard_rows = [
            DirectLabel(
                parent=self.leaderboard_panel,
                text="",
                text_scale=0.027,
                text_fg=(1, 1, 1, 1),
                frameColor=(0, 0, 0, 0),
                pos=(0, 0, z),
            )
            for z in (0.035, -0.055)
        ]
        self.leaderboard_panel.hide()

    def _apply_leaderboard_profiles(self, profiles: Any) -> None:
        """Validate room profile snapshots before displaying server-owned wins."""
        if not isinstance(profiles, list):
            return
        for profile in profiles:
            if not isinstance(profile, dict):
                continue
            player_id = profile.get("player_id")
            login = profile.get("login")
            wins = profile.get("wins")
            if (
                not isinstance(player_id, str)
                or not isinstance(login, str)
                or (wins is not None and (isinstance(wins, bool) or not isinstance(wins, int) or wins < 0))
            ):
                continue
            self._leaderboard_profiles[player_id] = (login, wins)
        self._refresh_leaderboard()

    def _refresh_leaderboard(self) -> None:
        """Order the local driver first and refresh both visible HUD rows."""
        players = list(self._leaderboard_profiles.items())
        players.sort(key=lambda item: item[0] != self.player_id)
        for index, row in enumerate(self.leaderboard_rows):
            if index >= len(players):
                row["text"] = ""
                continue
            player_id, (login, wins) = players[index]
            marker = " (YOU)" if player_id == self.player_id else ""
            win_text = str(wins) if wins is not None else "-"
            row["text"] = f"{login[:14]}{marker}   {win_text} W"

    def _set_leaderboard_visible(self, visible: bool) -> None:
        if visible:
            self._refresh_leaderboard()
            self.leaderboard_panel.show()
        else:
            self.leaderboard_panel.hide()

    def update_engine(self, is_on: bool) -> None:
        if is_on:
            self.engine_circle_np.setColorScale(0.15, 0.85, 0.28, 1.0)
        else:
            self.engine_circle_np.setColorScale(0.85, 0.15, 0.15, 1.0)

    def update_engine_temp(self, overheat_level: float, is_overheated: bool) -> None:
        ratio = max(0.0, min(1.0, overheat_level / 100.0))
        self.therm_fill_np.setSz(max(0.02, ratio))

        if is_overheated or ratio >= 0.8:
            color = (0.95, 0.14, 0.14, 1.0)
        elif ratio >= 0.5:
            color = (0.95, 0.55, 0.10, 1.0)
        else:
            color = (0.18, 0.75, 0.35, 1.0)

        self.therm_fill_np.setColorScale(*color)
        self.therm_bulb_np.setColorScale(*color)

    def update_speedometer(self, speed: float, gear: int = 1, clutch: bool = False) -> None:
        abs_speed = abs(speed)
        kmh = int(abs_speed)

        clamped_speed = min(self._speed_max_dial, abs_speed)
        ratio = clamped_speed / self._speed_max_dial
        angle_deg = self._speed_start_deg + ratio * (self._speed_end_deg - self._speed_start_deg)
        self.speed_needle.setR(-angle_deg)

        self.digital_speed_label["text"] = str(kmh)

        if gear == -1:
            gear_text = "R"
        elif gear == 0:
            gear_text = "N"
        else:
            gear_text = str(gear)

        self.gear_label["text"] = f"{gear_text} [C]" if clutch else gear_text

    def update_score(self, score: int) -> None:
        self.score_label["text"] = f"LAPS: {score}/{TOTAL_RACE_LAPS}"

    def _build_ability_ui(self) -> None:
        self.ability_slot_frame = DirectFrame(
            parent=self.game.aspect2d,
            frameColor=(0.04, 0.06, 0.10, 0.92),
            frameSize=(-0.15, 0.15, -0.15, 0.15),
            pos=(0.0, 0, -0.78),
        )
        self.ability_icon_bg = self.ability_slot_frame.attachNewNode(
            self._create_rect_geom(-0.11, 0.11, -0.07, 0.11, (0.18, 0.22, 0.28, 1.0))
        )
        self.ability_icon_text = DirectLabel(
            parent=self.ability_slot_frame,
            text="—",
            text_scale=0.065,
            text_fg=(1, 1, 1, 1),
            frameColor=(0, 0, 0, 0),
            pos=(0.0, 0, 0.005),
        )
        self.ability_name_label = DirectLabel(
            parent=self.ability_slot_frame,
            text="[R] ПУСТО",
            text_scale=0.026,
            text_fg=(0.85, 0.90, 0.98, 1.0),
            frameColor=(0, 0, 0, 0),
            pos=(0.0, 0, -0.12),
        )
        self.ability_slot_frame.hide()

        self.off_track_label = DirectLabel(
            parent=self.game.aspect2d,
            text="",
            text_scale=0.055,
            text_fg=(1.0, 0.3, 0.25, 1.0),
            frameColor=(0.05, 0.02, 0.02, 0.88),
            frameSize=(-0.55, 0.55, -0.04, 0.06),
            pos=(0.0, 0, 0.35),
        )
        self.off_track_label.hide()

        self.choice_overlay = DirectFrame(
            parent=self.game.aspect2d,
            frameColor=(0.02, 0.03, 0.06, 0.82),
            frameSize=(-0.78, 0.78, -0.34, 0.38),
            pos=(0.0, 0, 0.12),
        )
        DirectLabel(
            parent=self.choice_overlay,
            text="НОВЫЙ КРУГ: ВЫБЕРИТЕ СПОСОБНОСТЬ",
            text_scale=0.042,
            text_fg=(1.0, 0.88, 0.25, 1.0),
            frameColor=(0, 0, 0, 0),
            pos=(0.0, 0, 0.29),
        )
        self.choice_cards: list[dict[str, Any]] = []
        for idx, x_pos in enumerate((-0.37, 0.37)):
            card_btn = DirectButton(
                parent=self.choice_overlay,
                text="",
                frameColor=(0.08, 0.14, 0.22, 0.98),
                frameSize=(-0.33, 0.33, -0.28, 0.24),
                pos=(x_pos, 0, -0.02),
                command=self.select_ability_choice,
                extraArgs=[idx],
            )
            icon_box = card_btn.attachNewNode(
                self._create_rect_geom(-0.10, 0.10, 0.04, 0.20, (0.3, 0.5, 0.8, 1.0))
            )
            tag_lbl = DirectLabel(
                parent=card_btn,
                text="N2O",
                text_scale=0.05,
                text_fg=(1, 1, 1, 1),
                frameColor=(0, 0, 0, 0),
                pos=(0.0, 0, 0.105),
                state=DGG.DISABLED,
            )
            title_lbl = DirectLabel(
                parent=card_btn,
                text="",
                text_scale=0.034,
                text_fg=(1, 1, 1, 1),
                frameColor=(0, 0, 0, 0),
                pos=(0.0, 0, -0.02),
                state=DGG.DISABLED,
            )
            desc_lbl = DirectLabel(
                parent=card_btn,
                text="",
                text_scale=0.025,
                text_fg=(0.82, 0.88, 0.95, 1.0),
                frameColor=(0, 0, 0, 0),
                pos=(0.0, 0, -0.13),
                state=DGG.DISABLED,
            )
            self.choice_cards.append({
                "btn": card_btn,
                "icon_box": icon_box,
                "tag": tag_lbl,
                "title": title_lbl,
                "desc": desc_lbl,
            })
        self.choice_overlay.hide()

    def offer_lap_abilities(self, lap: int) -> None:
        if lap == self.ability_system.last_offered_lap:
            return
        # A completed lap replaces the previous equipped item with this lap's pick.
        self.ability_system.equipped = None
        self.ability_system.is_used = False
        self._reset_ability_slot_ui()
        choices = self.ability_system.roll_choices_for_lap(lap)
        for idx, ability in enumerate(choices):
            card = self.choice_cards[idx]
            card["icon_box"].setColorScale(*ability.color)
            card["tag"]["text"] = ability.tag
            card["title"]["text"] = ability.name
            card["desc"]["text"] = ability.desc
        self.choice_overlay.show()

    def _reset_ability_slot_ui(self) -> None:
        self.ability_icon_bg.setColorScale(0.18, 0.22, 0.28, 1.0)
        self.ability_icon_text["text"] = "—"
        self.ability_name_label["text"] = "[R] ПУСТО"
        self.choice_overlay.hide()

    def select_ability_choice(self, index: int) -> None:
        ability = self.ability_system.equip_by_index(index)
        if not ability:
            return
        self.ability_icon_bg.setColorScale(*ability.color)
        self.ability_icon_text["text"] = ability.tag
        self.ability_name_label["text"] = f"[R] {ability.name}"
        self.choice_overlay.hide()

    def consume_equipped_ability(self) -> str | None:
        ability = self.ability_system.consume()
        if not ability:
            return None
        self.ability_icon_bg.setColorScale(0.15, 0.17, 0.20, 0.7)
        self.ability_name_label["text"] = "ИСПОЛЬЗОВАНО"
        return ability.id

    def _label(self, text: str, y: float, *, scale: float) -> DirectLabel:
        return DirectLabel(
            parent=self.frame,
            text=text,
            text_fg=(0.92, 0.96, 1, 1),
            text_align=TextNode.ACenter,
            text_scale=scale,
            frameColor=(0, 0, 0, 0),
            pos=(0, 0, y),
        )

    def _button(self, text: str, y: float, command: Any) -> DirectButton:
        return DirectButton(
            parent=self.frame,
            text=text,
            text_scale=0.052,
            text_fg=(1, 1, 1, 1),
            frameColor=(0.10, 0.38, 0.62, 1),
            frameSize=(-0.48, 0.48, -0.075, 0.075),
            command=command,
            pos=(0, 0, y),
        )

    def _set_visible(self, widget: Any, visible: bool) -> None:
        widget.show() if visible else widget.hide()

    @staticmethod
    def _display_server_address(value: str) -> str:
        """Show only host and port even when settings contain a full WS URL."""
        candidate = value.strip()
        parsed = urlsplit(candidate if "://" in candidate else f"//{candidate}")
        return parsed.netloc or candidate

    @staticmethod
    def _normalize_websocket_url(value: str) -> str | None:
        """Turn an IP:port entry (or a legacy full URL) into the room endpoint."""
        candidate = value.strip()
        if not candidate:
            return None
        if "://" in candidate:
            parsed = urlsplit(candidate)
            scheme = parsed.scheme
            if scheme not in {"ws", "wss"}:
                return None
        else:
            parsed = urlsplit(f"//{candidate}")
            scheme = "ws"
        if not parsed.netloc or parsed.hostname is None:
            return None
        if parsed.username or parsed.password or parsed.fragment:
            return None
        try:
            port = parsed.port
        except ValueError:
            return None
        path = parsed.path.rstrip("/")
        if (
            port is None
            or not 1 <= port <= 65535
            or path not in {"", "/ws/rooms"}
            or parsed.query
        ):
            return None
        return f"{scheme}://{parsed.netloc}/ws/rooms"

    @staticmethod
    def _derive_api_base(websocket_url: str) -> str:
        """Use the manually configured WebSocket host for the HTTP account API."""
        parsed = urlsplit(websocket_url)
        scheme = {"ws": "http", "wss": "https"}.get(parsed.scheme, "http")
        if not parsed.netloc:
            return "http://127.0.0.1:8000"
        return f"{scheme}://{parsed.netloc}"

    def _show_auth_screen(self) -> None:
        """Ask for an account only after the player selects multiplayer."""
        self.game.gameplay_active = False
        self.game.render.hide()
        self._set_leaderboard_visible(False)
        self.frame.show()
        self.title["text"] = "ACCOUNT LOGIN"
        # The centered title fits the panel; BACK stays in its upper-left corner.
        self.title.setPos(0, 0, 0.48)
        self.status.setPos(0, 0, 0.23)
        self.back_button.setPos(-0.61, 0, 0.60)
        self.back_button.setScale(0.45)
        self.status["text"] = "Log in or create an account"
        self.room_label["text"] = ""
        for widget in (self.single_button, self.multiplayer_button):
            self._set_visible(widget, False)
        for widget in (
            self.create_button,
            self.room_entry,
            self.join_button,
            self.leave_button,
        ):
            self._set_visible(widget, False)
        for widget in (
            self.auth_login_entry,
            self.auth_password_entry,
            self.auth_server_entry,
            self.auth_server_label,
            self.auth_login_label,
            self.auth_password_label,
            self.auth_login_button,
            self.auth_register_button,
        ):
            self._set_visible(widget, True)
        self._set_visible(self.back_button, True)
        self.auth_login_entry["focus"] = 1
        self.auth_password_entry["focus"] = 0
        self.race_status.hide()
        self.race_leave_button.hide()
        self.race_ready_button.hide()
        self._set_keypad_visible(False)
        self._set_dashboard_visible(False)

    def login_account(self) -> None:
        self._submit_account_auth(register=False)

    def register_account(self) -> None:
        self._submit_account_auth(register=True)

    def _submit_account_auth(self, *, register: bool) -> None:
        endpoint = self._normalize_websocket_url(self.auth_server_entry.get())
        if endpoint is None:
            self.status["text"] = "Enter a valid server IP:port"
            return
        login = self.auth_login_entry.get().strip()
        password = self.auth_password_entry.get()
        if not login or not password:
            self.status["text"] = "Enter both login and password"
            return
        if register and len(password) < 8:
            self.status["text"] = "Password must be at least 8 characters"
            return
        self._pending_auth_endpoint = endpoint
        self._auth_client = AccountAuthClient(
            self._derive_api_base(endpoint), self._auth_results
        )
        if not self._auth_client.submit(login, password, register=register):
            self.status["text"] = "Account request is already in progress"
            return
        self.auth_login_button["state"] = DGG.DISABLED
        self.auth_register_button["state"] = DGG.DISABLED
        self.status["text"] = "Creating account…" if register else "Logging in…"

    def _show_main_menu(self) -> None:
        self.title["text"] = "DEATH RACES"
        self._set_leaderboard_visible(False)
        self.title.setPos(0, 0, 0.48)
        self.back_button.setPos(-0.38, 0, -0.60)
        self.back_button.setScale(0.75)
        self.status["text"] = "Select a game mode"
        self.room_label["text"] = ""
        self.room_entry["focus"] = 0
        self.auth_login_entry["focus"] = 0
        self.auth_password_entry["focus"] = 0
        self._remember_room_entry()
        self.race_status.hide()
        self.race_leave_button.hide()
        for widget in (
            self.auth_login_entry,
            self.auth_password_entry,
            self.auth_server_entry,
            self.auth_server_label,
            self.auth_login_label,
            self.auth_password_label,
            self.auth_login_button,
            self.auth_register_button,
        ):
            self._set_visible(widget, False)
        self.auth_login_button["state"] = DGG.NORMAL
        self.auth_register_button["state"] = DGG.NORMAL
        for widget in (self.single_button, self.multiplayer_button):
            self._set_visible(widget, True)
        for widget in (self.create_button, self.room_entry, self.join_button, self.leave_button, self.back_button):
            self._set_visible(widget, False)
        self._set_keypad_visible(False)
        self._set_dashboard_visible(False)

    def show_main_menu(self) -> None:
        self._show_main_menu()

    def show_multiplayer(self) -> None:
        # Authentication is needed for room traffic, but never for offline play.
        if not self._access_token:
            self._show_auth_screen()
            return
        self.title["text"] = "MULTIPLAYER"
        self.title.setPos(0, 0, 0.48)
        self.back_button.setPos(-0.38, 0, -0.60)
        self.back_button.setScale(0.75)
        # The account form shares this frame, so hide it before showing room actions.
        self.auth_login_entry["focus"] = 0
        self.auth_password_entry["focus"] = 0
        for widget in (
            self.auth_login_entry,
            self.auth_password_entry,
            self.auth_server_entry,
            self.auth_server_label,
            self.auth_login_label,
            self.auth_password_label,
            self.auth_login_button,
            self.auth_register_button,
        ):
            self._set_visible(widget, False)
        self.status["text"] = "Create or join a room"
        self.room_label["text"] = ""
        for widget in (self.single_button, self.multiplayer_button):
            self._set_visible(widget, False)
        for widget in (self.create_button, self.room_entry, self.join_button, self.back_button):
            self._set_visible(widget, True)
        self._set_visible(self.leave_button, False)
        self._set_keypad_visible(True)
        self.room_entry["focus"] = 1
        self._remember_room_entry()
        if self._input_diagnostics_enabled():
            print(
                "[input-debug] Multiplayer opened; DirectEntry focus:",
                self.room_entry.guiItem.getFocus(),
            )

    def start_single_player(self) -> None:
        self._set_leaderboard_visible(False)
        self.room_ready = False
        self.race_started = False
        self.race_ready_sent = False
        self.race_over = False
        self.game.reset_car_for_race()
        self.update_score(0)
        self.ability_system.reset()
        self._reset_ability_slot_ui()
        self.game.player.reset_abilities()
        self.game._ability_lap = 0
        self.game._ability_sector = 0
        self.game._was_on_finish_line = True
        self._reset_minimap_checkpoint_progress()
        self.offer_lap_abilities(0)
        if hasattr(self, "music_player"):
            self.music_player.shuffle_and_start()
        self.game.gameplay_active = True
        self.game.render.show()
        self.frame.hide()
        self.engine_button.show()
        self._set_dashboard_visible(True)

    def _enter_race_view(self) -> None:
        self.game.gameplay_active = True
        self.game.render.show()
        self.frame.hide()
        self.race_status["text"] = f"READY 0/2  |  ROOM {self.room_id or ''}"
        self.race_result_frame.hide()
        self.race_status.show()
        self.race_leave_button.show()
        self.race_ready_button.show()
        self._set_dashboard_visible(True)
        self._set_leaderboard_visible(True)

    def _return_to_room_lobby(self, status: str) -> None:
        self.game.gameplay_active = False
        self.game.render.hide()
        self.race_status.hide()
        self.race_result_frame.hide()
        self.race_leave_button.hide()
        self.race_ready_button.hide()
        self._set_dashboard_visible(False)
        self._set_leaderboard_visible(False)
        self.frame.show()
        self.title["text"] = "ROOM LOBBY"
        self.status["text"] = status
        self._set_visible(self.leave_button, True)

    def _publish_game_event(self, event_type: str, **payload: Any) -> None:
        self._game_events.put({"type": event_type, **payload})

    def drain_game_events(self) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        while True:
            try:
                events.append(self._game_events.get_nowait())
            except Empty:
                return events

    def send_car_controls(self, controls: dict[str, Any]) -> bool:
        if not self.room_ready or self.network is None:
            return False
        return self.network.send_message({"action": "CAR_CONTROLS", "controls": controls})

    def request_car_recovery(self) -> bool:
        """Ask the server to apply its checkpoint teleport for an off-track car."""
        if not self.room_ready or self.network is None:
            return False
        return self.network.send_message({"action": "RECOVER_CAR"})

    def send_ready(self) -> None:
        if self.race_ready_sent or self.network is None or not self.room_ready:
            return
        if self.network.send_message({"action": "READY"}):
            self.race_ready_sent = True
            self.race_ready_button["text"] = "READY ✓"
            self.race_ready_button["frameColor"] = (0.14, 0.52, 0.24, 0.95)

    def create_room(self) -> None:
        self._connect_for_room({"action": "CREATE"}, "Creating room…")

    def join_room(self) -> None:
        room_id = self.room_entry.get().strip()
        if not re.fullmatch(r"[0-9]{5}", room_id):
            self.status["text"] = "Room number must contain exactly five digits"
            return
        self._connect_for_room({"action": "JOIN", "room_id": room_id}, "Connecting to room…")

    def _set_keypad_visible(self, visible: bool) -> None:
        for button in self.keypad_buttons:
            self._set_visible(button, visible)

    def append_room_digit(self, digit: str) -> None:
        if digit not in self._ROOM_DIGITS:
            return
        current = "".join(
            character for character in self.room_entry.get()
            if character in self._ROOM_DIGITS
        )[:5]
        if len(current) >= 5:
            return
        cursor = min(self.room_entry.getCursorPosition(), len(current))
        updated = current[:cursor] + digit + current[cursor:]
        self.room_entry.enterText(updated)
        self.room_entry.setCursorPosition(cursor + 1)
        self._remember_room_entry()

    def delete_room_digit(self) -> None:
        current = "".join(
            character for character in self.room_entry.get()
            if character in self._ROOM_DIGITS
        )[:5]
        cursor = min(self.room_entry.getCursorPosition(), len(current))
        if cursor == 0:
            return
        self.room_entry.enterText(current[:cursor - 1] + current[cursor:])
        self.room_entry.setCursorPosition(cursor - 1)
        self._remember_room_entry()

    def clear_room_digits(self) -> None:
        self.room_entry.enterText("")
        self._remember_room_entry()

    @staticmethod
    def _input_diagnostics_enabled() -> bool:
        return os.getenv("GAMELAB_INPUT_DIAGNOSTICS") == "1"

    def _on_room_entry_focus(self) -> None:
        if self._input_diagnostics_enabled():
            print(
                "[input-debug] DirectEntry focus-in; actual focus:",
                self.room_entry.guiItem.getFocus(),
            )

    def _on_room_entry_blur(self) -> None:
        if self._input_diagnostics_enabled():
            print("[input-debug] DirectEntry focus-out")

    def _on_room_entry_type(self, *_event_args: Any) -> None:
        entered = self.room_entry.get()
        filtered = "".join(character for character in entered if "0" <= character <= "9")[:5]
        if filtered != entered:
            self.room_entry.enterText(filtered)
        if self._input_diagnostics_enabled():
            print(
                f"[input-debug] DirectEntry type event; focus="
                f"{self.room_entry.guiItem.getFocus()}, text={self.room_entry.get()!r}"
            )

    @staticmethod
    def _validated_car_state(raw_state: Any) -> dict[str, Any] | None:
        fields = ("x", "y", "z", "heading", "speed")
        if not isinstance(raw_state, dict):
            return None
        state: dict[str, Any] = {}
        for field in fields:
            value = raw_state.get(field)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None
            try:
                numeric_value = float(value)
            except (OverflowError, ValueError):
                return None
            if not math.isfinite(numeric_value) or abs(numeric_value) > 1_000_000:
                return None
            state[field] = numeric_value
        for field in ("engine_on", "is_off_track", "is_overheated", "recovered"):
            value = raw_state.get(field)
            if isinstance(value, bool):
                state[field] = value
        value = raw_state.get("overheat_level")
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            state["overheat_level"] = max(0.0, min(100.0, float(value)))
        for field in ("nitro_timer",):
            value = raw_state.get(field)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                state[field] = max(0.0, float(value))
        for field in ("velocity_x", "velocity_y"):
            value = raw_state.get(field)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                state[field] = max(-1_000_000.0, min(1_000_000.0, float(value)))
        value = raw_state.get("off_track_timer")
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            state["off_track_timer"] = max(0.0, float(value))
        return state

    def queue_raw_room_key(self, button: str) -> None:
        if not self.room_entry.guiItem.getFocus():
            return
        if button not in self._ROOM_DIGITS and button not in {"backspace", "delete"}:
            return

        if self._pending_room_snapshot is None:
            self._pending_room_snapshot = (
                self._last_room_text, self._last_room_cursor
            )
        self._pending_room_keys.append(button)

    def _flush_raw_room_keys(self) -> None:
        if not self._pending_room_keys:
            return

        pending = self._pending_room_keys
        snapshot = self._pending_room_snapshot
        self._pending_room_keys = []
        self._pending_room_snapshot = None
        if snapshot is None or not self.room_entry.guiItem.getFocus():
            return

        original_text, original_cursor = snapshot
        current_text = self.room_entry.get()
        if current_text != original_text:
            if self._input_diagnostics_enabled():
                print("[input-debug] Native DirectEntry input handled this frame")
            return

        text = original_text
        cursor = min(original_cursor, len(text))
        for button in pending:
            if button in self._ROOM_DIGITS:
                if len(text) < 5:
                    text = text[:cursor] + button + text[cursor:]
                    cursor += 1
            elif button == "backspace" and cursor > 0:
                text = text[:cursor - 1] + text[cursor:]
                cursor -= 1
            elif button == "delete" and cursor < len(text):
                text = text[:cursor] + text[cursor + 1:]

        if text != original_text:
            self.room_entry.enterText(text)
            self.room_entry.setCursorPosition(cursor)
        if self._input_diagnostics_enabled():
            print(f"[input-debug] Raw-key fallback applied; text={text!r}")

    def _remember_room_entry(self) -> None:
        self._last_room_text = self.room_entry.get()
        self._last_room_cursor = self.room_entry.getCursorPosition()

    def _connect_for_room(self, request: dict[str, str], status: str) -> None:
        if not self._access_token:
            self.status["text"] = "Log in from the account screen first"
            return
        if self.network is not None:
            if self.network.state.status not in (ConnectionStatus.STOPPED, ConnectionStatus.DISCONNECTED):
                self.status["text"] = "A room connection is already active"
                return
            self.network.disconnect(timeout=0)
        self.network = NetworkClient(self._endpoint, auth_token=self._access_token)
        self._leaderboard_profiles.clear()
        self._refresh_leaderboard()
        self._action_pending = request["action"]
        self._first_message = request
        self.room_id = request.get("room_id")
        self.player_id = None
        self.room_ready = False
        self.race_started = False
        self.race_ready_sent = False
        self.race_over = False
        self.status["text"] = status
        self._show_lobby()
        self.network.connect()

    def _show_lobby(self) -> None:
        self.game.gameplay_active = False
        self.game.render.hide()
        self._set_dashboard_visible(False)
        self._set_leaderboard_visible(False)
        self.frame.show()
        self.title["text"] = "ROOM LOBBY"
        self._set_visible(self.single_button, False)
        self._set_visible(self.multiplayer_button, False)
        for widget in (self.create_button, self.room_entry, self.join_button, self.back_button):
            self._set_visible(widget, False)
        self.room_entry["focus"] = 0
        self._set_keypad_visible(False)
        self.race_status.hide()
        self.race_result_frame.hide()
        self.race_leave_button.hide()
        self._set_visible(self.leave_button, True)

    def leave_room(self) -> None:
        self._publish_game_event("ROOM_LEFT")
        self.room_ready = False
        self.race_started = False
        self.race_ready_sent = False
        self.race_over = False
        if self.network is not None:
            self.network.disconnect(timeout=0)
            self.network = None
        self._action_pending = None
        self.room_id = None
        self.player_id = None
        self.race_status.hide()
        self.race_result_frame.hide()
        self.race_leave_button.hide()
        self.race_ready_button.hide()
        self.frame.show()
        self._show_main_menu()
        self.game.gameplay_active = False
        self.game.render.hide()
        self._set_dashboard_visible(False)

    def update(self) -> None:
        if hasattr(self, "music_player"):
            self.music_player.update()
        self._flush_raw_room_keys()
        self._remember_room_entry()
        self._process_auth_results()
        if self.network is None:
            return
        for message in self.network.drain_messages():
            event_type = message.get("type")
            if event_type == "NETWORK_CONNECTED":
                if self._action_pending is not None:
                    if self.network.send_message(self._first_message):
                        self._action_pending = None
                    else:
                        self.status["text"] = "Could not send room request"
            elif event_type == "ROOM_CREATED":
                room_id = message.get("room_id")
                player_id = message.get("player_id")
                if not isinstance(room_id, str) or not isinstance(player_id, str):
                    logger.warning("Ignoring malformed ROOM_CREATED message: %r", message)
                    continue
                self.room_id = room_id
                self.player_id = player_id
                self._apply_leaderboard_profiles(message.get("players"))
                self._set_room_waiting()
            elif event_type == "ROOM_JOINED":
                room_id = message.get("room_id")
                player_id = message.get("player_id")
                other_player_ids = message.get("other_player_ids", [])
                if (
                    not isinstance(room_id, str)
                    or not isinstance(player_id, str)
                    or not isinstance(other_player_ids, list)
                    or any(
                    not isinstance(other_id, str) for other_id in other_player_ids
                    )
                ):
                    logger.warning("Ignoring malformed ROOM_JOINED message: %r", message)
                    continue
                self.room_id = room_id
                self.player_id = player_id
                self._apply_leaderboard_profiles(message.get("players"))
                self.room_ready = message.get("state") == "READY"
                if self.room_ready:
                    self.race_started = False
                    self.race_ready_sent = False
                    self.race_over = False
                    self.race_ready_button["text"] = "READY TO RACE"
                    self.race_ready_button["frameColor"] = (0.12, 0.42, 0.2, 0.95)
                    for other_id in other_player_ids:
                        self._publish_game_event("PLAYER_JOINED", player_id=other_id)
                    self._enter_race_view()
            elif event_type == "PLAYER_JOINED":
                joined_player_id = message.get("player_id")
                if not isinstance(joined_player_id, str) or joined_player_id == self.player_id:
                    continue
                profile = message.get("profile")
                self._apply_leaderboard_profiles([profile])
                self.room_id = str(message.get("room_id", self.room_id or ""))
                self.room_ready = message.get("state") == "READY"
                self.race_started = False
                self.race_ready_sent = False
                self.race_over = False
                self.race_ready_button["text"] = "READY TO RACE"
                self.race_ready_button["frameColor"] = (0.12, 0.42, 0.2, 0.95)
                self.status["text"] = "READY — second player connected"
                self.room_label["text"] = f"ROOM {self.room_id}"
                if self.room_ready:
                    self._publish_game_event("PLAYER_JOINED", player_id=joined_player_id)
                    self._enter_race_view()
            elif event_type == "PLAYER_LEFT":
                left_player_id = message.get("player_id")
                if isinstance(left_player_id, str) and left_player_id != self.player_id:
                    self._leaderboard_profiles.pop(left_player_id, None)
                    self._refresh_leaderboard()
                    self._publish_game_event("PLAYER_LEFT", player_id=left_player_id)
                self.room_ready = False
                if not self.race_over:
                    self._return_to_room_lobby("Waiting for second player…")
            elif event_type == "CAR_STATE":
                player_id = message.get("player_id")
                state = self._validated_car_state(message.get("state"))
                if not isinstance(player_id, str) or state is None:
                    logger.warning("Ignoring malformed CAR_STATE message: %r", message)
                    continue
                self._publish_game_event(
                    "CAR_STATE", player_id=player_id, state=state
                )
            elif event_type == "PLAYER_READY":
                if message.get("player_id") == self.player_id:
                    self.race_ready_sent = True
                self.race_status["text"] = (
                    f"READY {message.get('ready_count', 0)}/2  |  ROOM {self.room_id or ''}"
                )
            elif event_type == "COUNTDOWN":
                self.race_status["text"] = f"STARTING IN {message.get('seconds', '?')}"
            elif event_type == "RACE_STARTED":
                # The server sends both clean spawn snapshots so a new race cannot
                # inherit the previous gear, pose, heat, or ability state.
                local_state = None
                cars = message.get("cars")
                if isinstance(cars, list):
                    for car_entry in cars:
                        if not isinstance(car_entry, dict):
                            continue
                        if car_entry.get("player_id") == self.player_id:
                            local_state = self._validated_car_state(car_entry.get("state"))
                            break
                self.game.reset_car_for_race(local_state)
                self.ability_system.reset()
                self._reset_ability_slot_ui()
                self._reset_minimap_checkpoint_progress()
                self.race_started = True
                self.update_score(0)
                self.offer_lap_abilities(0)
                if hasattr(self, "music_player"):
                    self.music_player.shuffle_and_start()
                self.race_status["text"] = f"GO!  |  LAP 0/{TOTAL_RACE_LAPS}"
                self.race_ready_button.hide()
            elif event_type in {"CHECKPOINT", "LAP_STARTED", "LAP_COMPLETED"}:
                player_id = message.get("player_id")
                lap = message.get("lap", 0)
                if player_id == self.player_id:
                    if event_type in {"LAP_STARTED", "LAP_COMPLETED"}:
                        self.offer_lap_abilities(lap)
                    if event_type == "CHECKPOINT":
                        checkpoint_name = message.get("checkpoint")
                        if isinstance(checkpoint_name, str):
                            self.mark_minimap_checkpoint_passed(
                                checkpoint_name, message.get("next_checkpoint")
                            )
                        else:
                            self._set_minimap_next_checkpoint(message.get("next_checkpoint"))
                        # The minimap circles show checkpoint progress; avoid a duplicate text label.
                        self.race_status["text"] = f"LAP {lap}/{TOTAL_RACE_LAPS}"
                    else:
                        self._reset_minimap_checkpoint_progress(message.get("next_checkpoint"))
                        if event_type == "LAP_COMPLETED":
                            self.update_score(lap)
                        self.race_status["text"] = f"LAP {lap}/{TOTAL_RACE_LAPS}"
            elif event_type == "ABILITY_USED":
                ability = message.get("ability")
                player_id = message.get("player_id")
                if ability == "oil":
                    self.game._spawn_oil_puddle(
                        Vec3(message.get("x", 0.0), message.get("y", 0.0), message.get("z", 0.0)))
                if player_id == self.player_id:
                    # The authoritative event confirms the effect; mirror its local visuals.
                    if ability == "nitro":
                        self.game.player.activate_nitro()
                    elif ability == "coolant":
                        self.game.player.activate_coolant()
            elif event_type in {"RACE_FINISHED", "RACE_ABORTED"}:
                self._apply_leaderboard_profiles(message.get("players"))
                winner_id = message.get("winner_id")
                if event_type == "RACE_ABORTED":
                    self.race_started = False
                    self.room_ready = False
                    self.race_over = False
                    self._return_to_room_lobby("Race cancelled: player disconnected")
                    continue
                winner_profile = self._leaderboard_profiles.get(winner_id)
                winner_name = winner_profile[0] if winner_profile else "Player"
                if message.get("reason") == "opponent_disconnected":
                    result_text = f"{winner_name} ПОБЕДИЛ — СОПЕРНИК ОТКЛЮЧИЛСЯ"
                elif isinstance(winner_id, str):
                    result_text = f"{winner_name} ПОБЕДИЛ!  |  {TOTAL_RACE_LAPS} КРУГОВ"
                else:
                    result_text = "ГОНКА ЗАВЕРШЕНА"
                self.race_started = False
                self.room_ready = False
                self.race_over = True
                self._set_dashboard_visible(False)
                self.race_status.hide()
                self.race_leave_button.hide()
                self.race_ready_button.hide()
                self.race_result_detail["text"] = result_text
                self.race_result_frame.show()
            elif event_type == "ERROR":
                self.status["text"] = str(message.get("detail", "Room request failed"))
                self._action_pending = None
            elif event_type in ("NETWORK_ERROR", "NETWORK_DISCONNECTED"):
                detail = message.get("detail") or message.get("code") or "Connection lost"
                self.status["text"] = f"Connection error: {detail}"
                self._action_pending = None
                if self.room_id is not None:
                    self.room_ready = False
                    self._publish_game_event("ROOM_CONNECTION_LOST")
                    self._return_to_room_lobby(self.status["text"])

        if self.network.state.status is ConnectionStatus.CONNECTING and self._action_pending:
            self.status["text"] = "Connecting to server…"

    def _process_auth_results(self) -> None:
        """Apply account worker results on Panda3D's main thread."""
        while True:
            try:
                result = self._auth_results.get_nowait()
            except Empty:
                return
            self.auth_login_button["state"] = DGG.NORMAL
            self.auth_register_button["state"] = DGG.NORMAL
            if result.get("type") == "AUTH_SUCCESS":
                token = result.get("access_token")
                login = result.get("login")
                if not isinstance(token, str) or not isinstance(login, str):
                    self.status["text"] = "Server returned an invalid login response"
                    continue
                # Keep the short-lived token in memory and use the address just authenticated.
                self._access_token = token
                self._endpoint = self._pending_auth_endpoint
                self.auth_password_entry.enterText("")
                # Continue into room creation/joining after multiplayer login.
                self.show_multiplayer()
                self.status["text"] = f"Welcome, {login}"
            else:
                self.status["text"] = str(result.get("detail", "Login failed"))

    def _set_room_waiting(self) -> None:
        self.status["text"] = "Waiting for second player…"
        self.room_label["text"] = f"ROOM {self.room_id}"

    def destroy(self) -> None:
        if self._closed:
            return
        self._closed = True
        if hasattr(self, "music_player"):
            self.music_player.destroy()
        if self.network is not None:
            self.network.disconnect(timeout=0)
        self.frame.destroy()
        self.dashboard_root.removeNode()
        self.minimap_root.removeNode()
