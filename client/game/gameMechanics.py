import os
import sys
from direct.showbase.ShowBase import ShowBase
from direct.task.Task import Task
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
    NodePath
)
import simplepbr
import math

from .character import Character
from .interface import Interface
from .map import Map
from .remote_car import RemoteCar


class GameMechanics(ShowBase):
    def __init__(self) -> None:
        super().__init__()
        simplepbr.init()

        props = WindowProperties()
        props.setForeground(True)
        self.win.requestProperties(props)
        self._last_win_size = (0, 0)
        self.accept("window-event", self._on_window_event)
        self._on_window_event(self.win)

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
        self.player = Character(self, Vec3(0, 0, 10))
        self.smooth_cam_heading = self.player.model.getH()
        self.gameplay_active = False

        self.camera_drift_offset = 0.0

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

        self.interface = Interface(self)
        self.score = 0
        self.lap_sector = 0
        self._was_on_finish = True

        cx = (self.interface._map_min_x + self.interface._map_max_x) * 0.5
        cy = (self.interface._map_min_y + self.interface._map_max_y) * 0.5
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
        self._state_send_elapsed = 0.0
        self._state_send_interval = 1.0 / 25.0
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
            "toggle_engine": (KeyboardButton.ascii_key("l"),),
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
            self.player.camera_heading = self.player.model.getH()
            self.player.camera_pitch = 15.0
        else:
            props.setCursorHidden(False)
            props.setMouseMode(WindowProperties.M_absolute)
        self.win.requestProperties(props)

    def toggle_car_engine(self) -> None:
        if not self.gameplay_active:
            return
        self.player.toggle_engine()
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

    def set_key(self, key: str, value: bool) -> None:
        self.key_map[key] = value

    def ground_collision(self) -> None:
        self.c_traveler.traverse(self.render)

        if self.c_queue.getNumEntries() > 0:
            self.c_queue.sortEntries()
            entry = self.c_queue.getEntry(0)
            ground_z = entry.getSurfacePoint(self.render).getZ()
            self.player.model.setZ(ground_z)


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
        cols = 14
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


    def _check_lap_progress(self, pos: Vec3) -> None:
        px, py = pos.getX(), pos.getY()

        if self.lap_sector < 3:
            target_x, target_y = self.sector_points[self.lap_sector]
            sector_radius = max(55.0, (self.interface._map_max_x - self.interface._map_min_x) * 0.28)
            if math.hypot(px - target_x, py - target_y) <= sector_radius:
                self.lap_sector += 1

        on_finish = (abs(px) <= 4.0) and (abs(py) <= 10.0)
        if on_finish and not self._was_on_finish:
            moving_forward_direction = self.player.velocity_vec.getX() < -0.5
            if self.lap_sector == 3 and moving_forward_direction:
                self.score += 100
                self.lap_sector = 0
                self.interface.update_score(self.score)

        self._was_on_finish = on_finish

    def game_loop(self, task: Task) -> int:
        if not self.gameplay_active:
            return task.cont

        self._poll_input()
        dt = self.clock.getDt()

        pos = self.player.get_pos()
        self.player.is_off_track = not self.interface.is_on_track(pos.getX(), pos.getY())
        self._check_lap_progress(pos)

        self.player.movement(self.key_map, dt)
        self.player.mouse_look(self.key_map, dt)
        self.ground_collision()
        self.update_camera(dt)
        self._update_remote_cars(dt)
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

    def _send_local_car_state(self, dt: float) -> None:
        if not self.interface.room_ready:
            self._state_send_elapsed = 0.0
            return

        self._state_send_elapsed += max(dt, 0.0)
        if self._state_send_elapsed < self._state_send_interval:
            return
        self._state_send_elapsed %= self._state_send_interval

        position = self.player.model.getPos(self.render)
        self.interface.send_car_state({
            "x": float(position.getX()),
            "y": float(position.getY()),
            "z": float(position.getZ()),
            "heading": float(self.player.model.getH(self.render)),
            "speed": float(self.player.speed),
        })

    def _remove_remote_car(self, player_id: str) -> None:
        remote_car = self.remote_cars.pop(player_id, None)
        if remote_car is not None:
            remote_car.destroy()

    def _clear_remote_cars(self) -> None:
        for remote_car in self.remote_cars.values():
            remote_car.destroy()
        self.remote_cars.clear()
