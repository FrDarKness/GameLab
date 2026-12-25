#eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIzIiwiaWF0IjoxNzk3ODk0MTg0LCJleHAiOjE3OTc4OTc3ODR9.548qU2bAiuPgT7xyxC90josM75sdSMSl1n7hN87msog
import os
#ver1
import sys
import math
from pathlib import Path
from panda3d.core import loadPrcFileData

# glTF assets must use identical world axes on Windows and Linux. Set this
# before ShowBase or any model loader is initialized.
loadPrcFileData("GameLab", "coordinate-system z-up-right")

from direct.showbase.ShowBase import ShowBase
from direct.task.Task import Task
from typing import Any
from direct.gui import DirectGuiGlobals as DGG
from panda3d.core import (
    CardMaker,
    WindowProperties,
    Vec3,
    ClockObject,
    Filename,
    getModelPath,
    ButtonThrower,
    KeyboardButton,
    MouseButton,
    CollisionTraverser,
    CollisionNode,
    CollisionRay,
    CollisionHandlerQueue,
    CollideMask,
    DirectionalLight,
    AmbientLight,
    NodePath,
    TransparencyAttrib,
)

from .character import Character
from .interface import Interface
from .map import Map
from .remote_car import RemoteCar
from shared.track_constants import (
    CAR_ROOT_GROUND_OFFSET,
    CAR_SPAWN_HEADING,
    CAR_SPAWN_X,
    CAR_SPAWN_Y,
    CAR_SPAWN_Z,
    RACE_START_CENTER,
    TRACK_CHECKPOINT_RADIUS,
    TRACK_ROUTE_CHECKPOINTS,
)


class GameMechanics(ShowBase):

    def __init__(self) -> None:
        super().__init__()

        props = WindowProperties()
        props.setForeground(True)
        self.win.requestProperties(props)

        self.input_diagnostics = os.getenv("GAMELAB_INPUT_DIAGNOSTICS") == "1"
        self._raw_button_throwers = []
        for index, button_thrower in enumerate(self.buttonThrowers or []):
            button_node = button_thrower.node()
            button_node.setKeystrokeEvent("keystroke")

            mouse_and_keyboard = NodePath(button_thrower.getParent().getParent())
            raw_button_thrower = mouse_and_keyboard.attachNewNode(
                ButtonThrower(f"GameLabRawButtons-{index}")
            )
            raw_button_thrower.node().setButtonDownEvent("gamelab-raw-button-down")
            raw_button_thrower.node().setKeystrokeEvent("gamelab-raw-keystroke")
            self._raw_button_throwers.append(raw_button_thrower)
            self.accept("gamelab-raw-button-down", self._on_panda_button_down)

            if self.input_diagnostics:
                print(
                    "[input-debug] input device:",
                    self.win.getInputDeviceName(index),
                    "class:",
                    self.win.getInputDevice(index).device_class,
                    "connected:",
                    self.win.getInputDevice(index).connected,
                    "window foreground:",
                    self.win.getProperties().getForeground(),
                    "keystroke event:",
                    repr(raw_button_thrower.node().getKeystrokeEvent()),
                )

        if self.input_diagnostics and not self._raw_button_throwers:
            print("[input-debug] Panda3D window has no ButtonThrower input devices")

        self.accept("gamelab-raw-button-down", self._on_panda_button_down)
        if self.input_diagnostics:
            self.accept("gamelab-raw-keystroke", self._log_keystroke)

        project_dir = os.path.dirname(os.path.abspath(__file__))
        vfs_path = Filename.from_os_specific(project_dir).getFullpath()
        getModelPath().append_path(vfs_path)

        self.render.setLightOff()

        self.clock = ClockObject.getGlobalClock()

        self.terrain = Map(self)
        # Spawn on the opening straight instead of above the map origin.
        self.player = Character(
            self,
            Vec3(CAR_SPAWN_X, CAR_SPAWN_Y, CAR_SPAWN_Z),
            heading=CAR_SPAWN_HEADING,
        )
        self.smooth_cam_heading = self.player.model.getH()
        self.gameplay_active = False

        self.camera_drift_offset = 0.0

        self.oil_puddles: list[dict[str, Any]] = []

        self.render.setShaderAuto()

        alight = AmbientLight('sky_ambient')
        alight.setColor((0.45, 0.48, 0.55, 1))
        alnp = self.render.attachNewNode(alight)
        self.render.setLight(alnp)

        dlight = DirectionalLight('sun_light')
        dlight.setColor((1.1, 1.1, 1.05, 1))
        dlnp = self.render.attachNewNode(dlight)
        dlnp.setHpr(35, -25, 0)
        self.render.setLight(dlnp)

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

        # Pick an installed font per platform so Cyrillic HUD text works on Linux too.
        font_candidates = (
            Path(r"C:\Windows\Fonts\arial.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
            Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"),
            # Omarchy's Arch-based image installs Liberation Sans in this directory.
            Path("/usr/share/fonts/liberation/LiberationSans-Regular.ttf"),
        )
        font_path = next((path for path in font_candidates if path.is_file()), None)
        if font_path is not None:
            try:
                cyrillic_font = self.loader.loadFont(
                    Filename.from_os_specific(str(font_path)).getFullpath()
                )
                if cyrillic_font is not None:
                    cyrillic_font.setPixelsPerUnit(60)
                    DGG.setDefaultFont(cyrillic_font)
            except OSError:
                pass

        self.interface = Interface(self)
        self.score = 0
        self.lap_sector = 0
        self._ability_lap = 0
        self._ability_sector = 0
        self._was_on_finish = True


        cx = (self.interface._map_min_x + self.interface._map_max_x) * 0.5
        cy = (self.interface._map_min_y + self.interface._map_max_y) * 0.5
        self._ability_sectors = [
            (cx, self.interface._map_min_y + (self.interface._map_max_y - self.interface._map_min_y) * 0.2),
            (self.interface._map_max_x - (self.interface._map_max_x - self.interface._map_min_x) * 0.2, cy),
            (cx, self.interface._map_max_y - (self.interface._map_max_y - self.interface._map_min_y) * 0.2),
        ]
        rx = (self.interface._map_max_x - self.interface._map_min_x) * 0.35
        ry = (self.interface._map_max_y - self.interface._map_min_y) * 0.35

        self.sector_points = [
            (cx - rx, cy),  # Сектор 1
            (cx, cy + ry),  # Сектор 2
            (cx + rx, cy),  # Сектор 3
        ]
        if cy < -10.0:
            self.sector_points[1] = (cx, cy - ry)

        self._create_finish_line()

        self.remote_cars: dict[str, RemoteCar] = {}
        # Solo recovery progress follows the same ordered road points as online races.
        self._singleplayer_last_position = Vec3(self.player.get_pos())
        self._singleplayer_checkpoint_index = 0
        self._singleplayer_lap_started = False
        self._state_send_elapsed = 0.0
        self._state_send_interval = 1.0 / 25.0
        self._pending_starter_jerk = False
        self._local_server_position: Vec3 | None = None
        self._local_server_heading: float | None = None
        self._off_track_candidate_time = 0.0
        self._on_track_candidate_time = 0.0
        self._off_track_notice_elapsed = 0.0
        self._recovery_request_elapsed = 0.0
        self.render.hide()

        self.taskMgr.add(self.game_loop, "GameLoopTask")
        self.taskMgr.add(self.interface_loop, "InterfaceTask")

    def _on_window_event(self, window) -> None:
        super().windowEvent(window)
        if window is None or not window.hasSize():
            return

        width = window.getXSize()
        height = window.getYSize()
        if width <= 0 or height <= 0:
            return

        aspect_ratio = width / float(height)

        if getattr(self, "camLens", None) is not None:
            self.camLens.setAspectRatio(aspect_ratio)
        if getattr(self, "cam", None) is not None and self.cam.node() is not None:
            lens = self.cam.node().getLens()
            if lens is not None:
                lens.setAspectRatio(aspect_ratio)

        if getattr(self, "aspect2d", None) is not None:
            self.aspect2d.setScale(1.0 / aspect_ratio, 1.0, 1.0)

        if hasattr(self, "interface") and self.interface is not None:
            self.interface.update_layout(aspect_ratio)

    def reset_car_for_race(self, state: dict[str, Any] | None = None) -> None:
        """Reset local controls and effects using the server's fresh spawn snapshot."""
        if state is None:
            pos = Vec3(CAR_SPAWN_X, CAR_SPAWN_Y, CAR_SPAWN_Z)
            heading = CAR_SPAWN_HEADING
        else:
            pos = Vec3(state["x"], state["y"], state["z"])
            heading = float(state["heading"])
        self.player.reset_for_race(pos, heading)
        self._local_server_position = Vec3(pos) if state is not None else None
        self._local_server_heading = heading if state is not None else None
        self._off_track_candidate_time = 0.0
        self._on_track_candidate_time = 0.0
        self._off_track_notice_elapsed = 0.0
        self._recovery_request_elapsed = 0.0
        self._state_send_elapsed = 0.0
        self._pending_starter_jerk = False
        for control in ("forward", "backward", "left", "right", "handbrake", "clutch"):
            self.key_map[control] = False
        self._ability_lap = 0
        self._ability_sector = 0
        self._was_on_finish_line = True
        self._singleplayer_last_position = Vec3(pos)
        self._singleplayer_checkpoint_index = 0
        self._singleplayer_lap_started = False
        for puddle in self.oil_puddles:
            puddle["node"].removeNode()
        self.oil_puddles.clear()
        self.interface.off_track_label.hide()

    def _on_panda_button_down(self, button: str) -> None:
        if self.input_diagnostics:
            print(f"[input-debug] Panda raw button down: {button!r}")
        interface = getattr(self, "interface", None)
        if interface is not None:
            interface.queue_raw_room_key(button)

    def _log_keystroke(self, character: str) -> None:
        print(f"[input-debug] Panda raw keystroke: {character!r}")

    def init_camera(self) -> None:
        self.disableMouse()
        self.camera.reparentTo(self.render)

    def init_input(self) -> None:
        self.key_map = {
            "forward": False,
            "backward": False,
            "left": False,
            "right": False,
            "handbrake": False,
            "clutch": False,
            "rmb": False
        }

        self._continuous_bindings = {
            "forward": (KeyboardButton.ascii_key("w"), KeyboardButton.up()),
            "backward": (KeyboardButton.ascii_key("s"), KeyboardButton.down()),
            "left": (KeyboardButton.ascii_key("a"), KeyboardButton.left()),
            "right": (KeyboardButton.ascii_key("d"), KeyboardButton.right()),
            "handbrake": (KeyboardButton.space(),),
            "clutch": (
                KeyboardButton.lshift(),
                KeyboardButton.rshift(),
                KeyboardButton.shift(),
            ),
        }
        self._action_bindings = {
            "shift_up": (KeyboardButton.ascii_key("q"),),
            "shift_down": (KeyboardButton.ascii_key("e"),),
            "toggle_engine": (KeyboardButton.ascii_key("f"),),
            "use_ability": (KeyboardButton.ascii_key("r"),),
            "exit": (KeyboardButton.escape(),),
        }
        self._prev_actions = {name: False for name in self._action_bindings}

        self.accept("window-event", self._on_window_event)

    def _is_any_button_down(self, buttons: tuple) -> bool:
        watcher = self.mouseWatcherNode
        if watcher is None:
            return False
        return any(watcher.isButtonDown(btn) for btn in buttons)

    def _poll_input(self) -> None:
        watcher = self.mouseWatcherNode
        if watcher is None:
            return

        for action, buttons in self._continuous_bindings.items():
            self.key_map[action] = self._is_any_button_down(buttons)

        rmb_pressed = watcher.isButtonDown(MouseButton.three())
        if rmb_pressed != self.key_map["rmb"]:
            self.set_rmb(rmb_pressed)

        for action, buttons in self._action_bindings.items():
            is_down = self._is_any_button_down(buttons)
            was_down = self._prev_actions[action]
            self._prev_actions[action] = is_down

            if is_down and not was_down:
                if action == "shift_up":
                    self._on_shift_up_press()
                elif action == "shift_down":
                    self._on_shift_down_press()
                elif action == "toggle_engine":
                    self.toggle_car_engine()
                elif action == "use_ability":
                    self._use_ability()
                elif action == "exit":
                    sys.exit()

    def set_rmb(self, value: bool) -> None:
        self.key_map["rmb"] = value
        props = WindowProperties()
        if value:
            props.setCursorHidden(True)
            if sys.platform == "darwin":
                props.setMouseMode(WindowProperties.M_confined)
            else:
                props.setMouseMode(WindowProperties.M_relative)
            # camera_heading is an offset from the car heading in update_camera;
            # copying the absolute heading here applies the car turn a second time.
            self.player.camera_heading = 0.0
            self.player.camera_pitch = 15.0
        else:
            props.setCursorHidden(False)
            props.setMouseMode(WindowProperties.M_absolute)
        self.win.requestProperties(props)

    def toggle_car_engine(self) -> None:
        if not self.gameplay_active:
            return
        _, starter_jerk = self.player.toggle_engine()
        if self.interface.room_ready and self.interface.race_started and starter_jerk:
            self._pending_starter_jerk = True
        self.interface.update_engine(self.player.engine_on)

    def shift_gear_up(self) -> None:
        if self.gameplay_active:
            self.player.shift_up()

    def shift_gear_down(self) -> None:
        if self.gameplay_active:
            self.player.shift_down()

    def _on_shift_up_press(self) -> None:
        if not self.gameplay_active:
            return
        self.player.shift_up(self.key_map.get("clutch", False))

    def _on_shift_down_press(self) -> None:
        if not self.gameplay_active:
            return
        self.player.shift_down(self.key_map.get("clutch", False))

    def _use_ability(self) -> None:
        if not self.gameplay_active:
            return
        ability_id = self.interface.consume_equipped_ability()
        if not ability_id:
            return

        if self.interface.room_ready and self.interface.race_started:
            # The server owns multiplayer ability state and broadcasts the result.
            if self.interface.network is not None:
                self.interface.network.send_message({
                    "action": "USE_ABILITY",
                    "ability": ability_id,
                })
            return

        if ability_id == "nitro":
            self.player.activate_nitro()
        elif ability_id == "coolant":
            self.player.activate_coolant()
        elif ability_id == "pitstop":
            self._respawn_at_checkpoint()
        elif ability_id == "spikes":
            self.player.activate_spiked_tires()
        elif ability_id == "jump":
            self.player.activate_jump()
        elif ability_id == "oil":
            back_vec = self.render.getRelativeVector(self.player.model, Vec3(0, -3.5, 0))
            puddle_pos = self.player.get_pos() + back_vec
            self._spawn_oil_puddle(puddle_pos)

    def _respawn_at_checkpoint(self) -> None:
        self.player.model.setPos(self.player.last_checkpoint_pos)
        self.player.model.setH(self.player.last_checkpoint_heading)
        self.ground_collision()
        self.player.speed = 0.0
        self.player.velocity_vec = Vec3(0, 0, 0)
        # A local recovery jump must not be interpreted as driving through a gate.
        self._singleplayer_last_position = Vec3(self.player.get_pos())
        self.player.off_track_timer = 0.0
        self._off_track_notice_elapsed = 0.0
        self.player.is_off_track = not self.interface.is_on_track(
            self.player.get_pos().getX(),
            self.player.get_pos().getY(),
        )
        self.interface.off_track_label.hide()

    @staticmethod
    def _segment_reaches_point(
        previous: Vec3, current: Vec3, point_x: float, point_y: float, radius: float
    ) -> bool:
        """Detect a fast local car crossing a checkpoint's circular road zone."""
        dx = current.getX() - previous.getX()
        dy = current.getY() - previous.getY()
        length_sq = dx * dx + dy * dy
        if length_sq <= 1e-9:
            closest_x, closest_y = previous.getX(), previous.getY()
        else:
            t = ((point_x - previous.getX()) * dx + (point_y - previous.getY()) * dy) / length_sq
            t = max(0.0, min(1.0, t))
            closest_x = previous.getX() + dx * t
            closest_y = previous.getY() + dy * t
        return (closest_x - point_x) ** 2 + (closest_y - point_y) ** 2 <= radius * radius

    @staticmethod
    def _segment_crosses_start(previous: Vec3, current: Vec3) -> bool:
        """Use the server's one-way start crossing to arm or reset solo recovery progress."""
        start_x, start_y = RACE_START_CENTER
        previous_side = -(previous.getX() - start_x)
        current_side = -(current.getX() - start_x)
        if not (previous_side <= 0.0 < current_side):
            return False
        ratio = -previous_side / (current_side - previous_side)
        crossing_y = previous.getY() + (current.getY() - previous.getY()) * ratio
        return abs(crossing_y - start_y) <= 35.0

    def _update_singleplayer_recovery_progress(self) -> None:
        """Save the most recently passed solo checkpoint, never the nearest future one."""
        current = Vec3(self.player.get_pos())
        previous = self._singleplayer_last_position
        self._singleplayer_last_position = current
        if self.interface.room_ready or self.interface.race_started or self.interface.race_over:
            return
        if self.player.is_off_track or self._off_track_candidate_time > 0.0 or self.player.is_airborne:
            return

        if not self._singleplayer_lap_started:
            if self._segment_crosses_start(previous, current):
                self._singleplayer_lap_started = True
                self._singleplayer_checkpoint_index = 0
                self.player.last_checkpoint_pos = Vec3(
                    RACE_START_CENTER[0], RACE_START_CENTER[1], CAR_SPAWN_Z
                )
                self.player.last_checkpoint_heading = self.player.model.getH()
                next_name = TRACK_ROUTE_CHECKPOINTS[0][0] if TRACK_ROUTE_CHECKPOINTS else None
                self.interface._reset_minimap_checkpoint_progress(next_name)
            return

        if self._singleplayer_checkpoint_index < len(TRACK_ROUTE_CHECKPOINTS):
            name, checkpoint_x, checkpoint_y = TRACK_ROUTE_CHECKPOINTS[
                self._singleplayer_checkpoint_index
            ]
            if self._segment_reaches_point(
                previous, current, checkpoint_x, checkpoint_y, TRACK_CHECKPOINT_RADIUS
            ):
                self.player.last_checkpoint_pos = Vec3(
                    checkpoint_x, checkpoint_y, CAR_SPAWN_Z
                )
                self.player.last_checkpoint_heading = self.player.model.getH()
                self._singleplayer_checkpoint_index += 1
                next_name = (
                    TRACK_ROUTE_CHECKPOINTS[self._singleplayer_checkpoint_index][0]
                    if self._singleplayer_checkpoint_index < len(TRACK_ROUTE_CHECKPOINTS)
                    else "start"
                )
                self.interface.mark_minimap_checkpoint_passed(name, next_name)
            return

        if self._segment_crosses_start(previous, current):
            self.player.last_checkpoint_pos = Vec3(
                RACE_START_CENTER[0], RACE_START_CENTER[1], CAR_SPAWN_Z
            )
            self.player.last_checkpoint_heading = self.player.model.getH()
            self._singleplayer_checkpoint_index = 0
            next_name = TRACK_ROUTE_CHECKPOINTS[0][0] if TRACK_ROUTE_CHECKPOINTS else None
            self.interface._reset_minimap_checkpoint_progress(next_name)

    def _spawn_oil_puddle(self, pos: Vec3) -> None:
        cm = CardMaker("oil_puddle")
        cm.setFrame(-1.8, 1.8, -1.8, 1.8)
        node = self.render.attachNewNode(cm.generate())
        node.setPos(pos.getX(), pos.getY(), pos.getZ() + 0.06)
        node.setP(-90)
        node.setColor(0.06, 0.04, 0.09, 0.92)
        node.setTransparency(TransparencyAttrib.MAlpha)
        self.oil_puddles.append({"node": node, "pos": Vec3(pos), "ttl": 5.0})

    def _update_abilities_and_hazards(self, dt: float) -> None:
        # A server snapshot can briefly clear the flag while local track detection
        # is still confirming the exit. Keep the warning driven by either source.
        off_track_notice = (
            self.player.is_off_track or self._off_track_candidate_time >= 0.15
        ) and not self.player.is_airborne
        if off_track_notice:
            self._off_track_notice_elapsed += dt
            self.player.off_track_timer += dt
            elapsed = max(self.player.off_track_timer, self._off_track_notice_elapsed)
            rem = max(0.0, self.player.off_track_limit - elapsed)
            self.interface.off_track_label["text"] = f"ВЫЛЕТ С ТРАССЫ! ВОЗВРАТ ЧЕРЕЗ {rem:.1f}с"
            self.interface.off_track_label.show()
            if elapsed >= self.player.off_track_limit:
                if self.interface.room_ready:
                    self._recovery_request_elapsed += dt
                    if self._recovery_request_elapsed >= 0.5:
                        if self.interface.request_car_recovery():
                            self._recovery_request_elapsed = 0.0
                else:
                    self._respawn_at_checkpoint()
        else:
            self._off_track_notice_elapsed = 0.0
            self._recovery_request_elapsed = 0.0
            self.player.off_track_timer = 0.0
            self.interface.off_track_label.hide()

        # 3. Лужи масла (живут 5 сек) и проверка заноса
        p_pos = self.player.get_pos()
        for puddle in list(self.oil_puddles):
            puddle["ttl"] -= dt
            if puddle["ttl"] <= 0.0:
                puddle["node"].removeNode()
                self.oil_puddles.remove(puddle)
                continue
            if not self.player.is_airborne:
                if math.hypot(p_pos.getX() - puddle["pos"].getX(), p_pos.getY() - puddle["pos"].getY()) < 2.2:
                    self.player.trigger_oil_slip()

        # 4. Выталкивание при столкновении со 2-м игроком (если нет шипов)
        for rcar in self.remote_cars.values():
            r_pos = rcar.node.getPos(self.render)
            dx = p_pos.getX() - r_pos.getX()
            dy = p_pos.getY() - r_pos.getY()
            dist = math.hypot(dx, dy)
            if 0.01 < dist < 3.4 and self.player.spiked_tires_timer <= 0.0:
                push_dir = Vec3(dx / dist, dy / dist, 0)
                self.player.velocity_vec += push_dir * (42.0 * dt * 10.0)
                self.player.model.setPos(self.player.get_pos() + push_dir * 0.35)

    def set_key(self, key: str, value: bool) -> None:
        self.key_map[key] = value

    def ground_collision(self) -> None:
        self.c_traveler.traverse(self.render)

        if self.c_queue.getNumEntries() > 0:
            self.c_queue.sortEntries()
            entry = self.c_queue.getEntry(0)
            ground_z = entry.getSurfacePoint(self.render).getZ()
            self.player.model.setZ(
                ground_z + CAR_ROOT_GROUND_OFFSET + self.player.jump_offset
            )

    def update_camera(self, dt: float) -> None:
        car_pos = self.player.get_pos()
        target_heading = self.player.model.getH() + self.player.camera_heading

        angle_diff = (target_heading - self.smooth_cam_heading + 180.0) % 360.0 - 180.0
        cam_follow_speed = 7.5
        self.smooth_cam_heading += angle_diff * min(1.0, cam_follow_speed * dt)

        rad_h = math.radians(self.smooth_cam_heading)
        rad_p = math.radians(self.player.camera_pitch)

        dist = 10.0
        cam_x = car_pos.getX() + dist * math.sin(rad_h) * math.cos(rad_p)
        cam_y = car_pos.getY() - dist * math.cos(rad_h) * math.cos(rad_p)
        cam_z = car_pos.getZ() + dist * math.sin(rad_p)

        self.camera.setPos(cam_x, cam_y, cam_z)
        self.camera.lookAt(car_pos.getX(), car_pos.getY(), car_pos.getZ() + 1.5)

    def _create_finish_line(self) -> None:
        from panda3d.core import CollisionNode, CollisionRay, CollisionHandlerQueue, CollisionTraverser

        finish_z = 0.05
        temp_trav = CollisionTraverser()
        temp_queue = CollisionHandlerQueue()
        temp_ray = CollisionRay(0.0, 0.0, 200.0, 0.0, 0.0, -1.0)
        ray_node = CollisionNode("finish_ray")
        ray_node.addSolid(temp_ray)
        ray_np = self.render.attachNewNode(ray_node)
        temp_trav.addCollider(ray_np, temp_queue)
        temp_trav.traverse(self.terrain.map)

        if temp_queue.getNumEntries() > 0:
            temp_queue.sortEntries()
            finish_z = temp_queue.getEntry(0).getSurfacePoint(self.render).getZ() + 0.04
        ray_np.removeNode()

        finish_node = self.render.attachNewNode("finish_line")
        finish_node.setPos(0.0, 0.0, finish_z)

        rows = 2
        # Match the server's x=0 finish plane and span the full road in Y.
        cols = 40
        cell_w = 1.1
        cell_l = 1.1
        cm = CardMaker("finish_cell")

        for r in range(rows):
            for c in range(cols):
                x0 = (r - rows / 2.0) * cell_w
                y0 = (c - cols / 2.0) * cell_l
                cm.setFrame(x0, x0 + cell_w, y0, y0 + cell_l)
                cell = finish_node.attachNewNode(cm.generate())
                cell.setP(-90)
                if (r + c) % 2 == 0:
                    cell.setColor(0.95, 0.95, 0.95, 1.0)
                else:
                    cell.setColor(0.08, 0.08, 0.10, 1.0)

    def _check_singleplayer_ability_lap(self, pos: Vec3) -> None:
        if self.interface.room_ready or self.interface.race_started:
            return

        px, py = pos.getX(), pos.getY()
        dist_from_start = math.hypot(px, py)

        if dist_from_start > 60.0 and not self.player.is_off_track:
            self._ability_sector = 1

        on_finish = (abs(px) <= 14.0) and (abs(py) <= 18.0)
        if on_finish and not getattr(self, "_was_on_finish_line", True):
            if self._ability_sector == 1:
                self._ability_lap += 1
                self._ability_sector = 0
                self.interface.offer_lap_abilities(self._ability_lap)

        self._was_on_finish_line = on_finish

    def game_loop(self, task: Task) -> int:
        if not self.gameplay_active:
            return task.cont

        self._poll_input()
        dt = self.clock.getDt()

        self._smooth_local_server_pose(dt)

        pos = self.player.get_pos()
        detected_off_track = not self.interface.is_on_track(pos.getX(), pos.getY())
        if detected_off_track:
            self._off_track_candidate_time += dt
            self._on_track_candidate_time = 0.0
            if self._off_track_candidate_time >= 0.15:
                self.player.is_off_track = True
        else:
            self._on_track_candidate_time += dt
            self._off_track_candidate_time = 0.0
            if self._on_track_candidate_time >= 0.25:
                self.player.is_off_track = False

        if not self.interface.room_ready and not self.interface.race_over:
            self.player.movement(self.key_map, dt)
        elif self.interface.room_ready and self.interface.race_started and not self.interface.race_over:
            # Multiplayer motion comes from the server, so update the retained
            # Character audio loops here instead of relying on movement().
            self.player.update_multiplayer_audio(self.key_map, dt)
        else:
            self.player.stop_vehicle_audio()
        self.player.mouse_look(self.key_map, dt)
        if not self.interface.room_ready and not self.interface.race_over:
            # In single-player, follow the collision surface. In multiplayer the
            # server's synchronized Z is authoritative, so do not snap it locally.
            self.ground_collision()
        self.update_camera(dt)
        self._update_remote_cars(dt)
        self._update_singleplayer_recovery_progress()
        self._update_abilities_and_hazards(dt)
        self._check_singleplayer_ability_lap(pos)
        self._send_local_car_state(dt)

        pos = self.player.get_pos()
        self.interface.update_speedometer(self.player.speed, self.player.gear, self.key_map["clutch"])
        self.interface.update_engine(self.player.engine_on)
        self.interface.update_engine_temp(self.player.overheat_level, self.player.is_overheated)
        self.interface.update_minimap(
            pos.getX(),
            pos.getY(),
            self.player.model.getH(),
            self.remote_cars,
        )

        return task.cont

    def interface_loop(self, task):
        self.interface.update()
        self._process_network_game_events()
        return task.cont

    def _process_network_game_events(self) -> None:
        for event in self.interface.drain_game_events():
            event_type = event.get("type")
            if event_type == "PLAYER_JOINED":
                player_id = event.get("player_id")
                if (
                    not isinstance(player_id, str)
                    or player_id == self.interface.player_id
                    or player_id in self.remote_cars
                ):
                    continue
                try:
                    self.remote_cars[player_id] = RemoteCar(self, player_id)
                except (OSError, ValueError) as exc:
                    print(f"Could not create remote car for {player_id}: {exc}")
            elif event_type == "PLAYER_LEFT":
                player_id = event.get("player_id")
                if isinstance(player_id, str):
                    self._remove_remote_car(player_id)
            elif event_type == "CAR_STATE":
                player_id = event.get("player_id")
                state = event.get("state")
                if not isinstance(player_id, str) or not isinstance(state, dict):
                    continue
                if player_id == self.interface.player_id:
                    # Keep server snapshots as interpolation targets to avoid visible snaps.
                    self._local_server_position = Vec3(
                        state["x"], state["y"], state["z"]
                    )
                    self._local_server_heading = float(state["heading"])
                    if state.get("recovered") is True:
                        # Recovery is a deliberate teleport, so snap once and clear the
                        # local exit debounce before the next controls packet is sent.
                        self.player.model.setPos(self._local_server_position)
                        self.player.model.setH(self._local_server_heading)
                        # Clear stale local motion so the next controls packet agrees
                        # with the server's recovered on-track state.
                        self.player.velocity_vec = Vec3(0, 0, 0)
                        self.player.jump_offset = 0.0
                        self.player.z_velocity = 0.0
                        self.player.is_airborne = False
                        self.player.engine_on = False
                        self.player.is_off_track = False
                        self.player.off_track_timer = 0.0
                        self._off_track_candidate_time = 0.0
                        self._on_track_candidate_time = 0.0
                        self._off_track_notice_elapsed = 0.0
                        self._recovery_request_elapsed = 0.0
                        self.interface.off_track_label.hide()
                    self.player.speed = state["speed"]
                    if isinstance(state.get("is_off_track"), bool):
                        self.player.is_off_track = state["is_off_track"]
                    if isinstance(state.get("off_track_timer"), (int, float)):
                        self.player.off_track_timer = float(state["off_track_timer"])
                    if isinstance(state.get("overheat_level"), (int, float)):
                        self.player.overheat_level = float(state["overheat_level"])
                    if isinstance(state.get("is_overheated"), bool):
                        self.player.is_overheated = state["is_overheated"]
                    # Preserve local F/Q/E inputs against delayed snapshots; still
                    # honor server-enforced off-track and overheat engine locks.
                    if self.player.is_off_track or (
                        self.player.is_overheated and self.player.overheat_level > 30.0
                    ):
                        self.player.engine_on = False
                    if isinstance(state.get("nitro_timer"), (int, float)):
                        self.player.nitro_timer = float(state["nitro_timer"])
                    if isinstance(state.get("spikes_timer"), (int, float)):
                        self.player.spiked_tires_timer = float(state["spikes_timer"])
                    self.player.is_airborne = state["z"] > CAR_SPAWN_Z + 0.02
                    if "velocity_x" in state and "velocity_y" in state:
                        self.player.velocity_vec = Vec3(
                            state["velocity_x"], state["velocity_y"], 0
                        )
                    else:
                        heading = math.radians(state["heading"])
                        self.player.velocity_vec = Vec3(
                            -math.sin(heading) * state["speed"],
                            math.cos(heading) * state["speed"], 0,
                        )
                    continue
                remote_car = self.remote_cars.get(player_id)
                if remote_car is None:
                    try:
                        remote_car = RemoteCar(self, player_id)
                    except (OSError, ValueError) as exc:
                        print(f"Could not create remote car for {player_id}: {exc}")
                        continue
                    self.remote_cars[player_id] = remote_car
                remote_car.set_target_state(
                    state["x"], state["y"], state["z"],
                    state["heading"], state["speed"],
                )
            elif event_type in {"ROOM_LEFT", "ROOM_CONNECTION_LOST"}:
                self._clear_remote_cars()

    def _update_remote_cars(self, dt: float) -> None:
        for remote_car in self.remote_cars.values():
            remote_car.update(dt)

    def _smooth_local_server_pose(self, dt: float) -> None:
        """Ease the local car toward server snapshots instead of snapping at 25 Hz."""
        if self._local_server_position is None or self._local_server_heading is None:
            return
        alpha = 1.0 - math.exp(-18.0 * max(0.0, dt))
        current = self.player.model.getPos(self.render)
        target = self._local_server_position
        self.player.model.setPos(self.render, current + (target - current) * alpha)
        current_heading = self.player.model.getH(self.render)
        delta = (self._local_server_heading - current_heading + 180.0) % 360.0 - 180.0
        self.player.model.setH(self.render, current_heading + delta * alpha)

    def _send_local_car_state(self, dt: float) -> None:
        if not self.interface.room_ready or not self.interface.race_started:
            self._state_send_elapsed = 0.0
            return

        self._state_send_elapsed += max(dt, 0.0)
        if self._state_send_elapsed < self._state_send_interval:
            return
        self._state_send_elapsed %= self._state_send_interval

        controls = {name: bool(self.key_map.get(name, False)) for name in (
            "forward", "backward", "left", "right", "handbrake", "clutch"
        )}
        controls.update(
            gear=self.player.gear,
            engine_on=self.player.engine_on,
            off_track=self.player.is_off_track,
            starter_jerk=self._pending_starter_jerk,
        )
        if self.interface.send_car_controls(controls):
            self._pending_starter_jerk = False

    def _remove_remote_car(self, player_id: str) -> None:
        remote_car = self.remote_cars.pop(player_id, None)
        if remote_car is not None:
            remote_car.destroy()

    def _clear_remote_cars(self) -> None:
        for remote_car in self.remote_cars.values():
            remote_car.destroy()
        self.remote_cars.clear()
