import os
import sys
import math
from direct.showbase.ShowBase import ShowBase
from direct.task.Task import Task
from panda3d.core import (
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
)

from .character import Character
from .interface import Interface
from .map import Map
from .remote_car import RemoteCar


class GameMechanics(ShowBase):
    """Own the Panda3D scene, frame tasks, input, and main-thread scene updates."""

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


            mouse_and_keyboard = button_thrower.getParent().getParent()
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
        self.gameplay_active = False

        self.camera_drift_offset = 0.0

        dlight = DirectionalLight('dlight')
        dlight.setColor((1, 1, 1, 1))
        dlnp = self.render.attachNewNode(dlight)
        dlnp.setHpr(0, -60, 0)
        self.render.setLight(dlnp)

        alight = AmbientLight('alight')
        alight.setColor((0.3, 0.3, 0.3, 1))
        alnp = self.render.attachNewNode(alight)
        self.render.setLight(alnp)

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
        self.remote_cars: dict[str, RemoteCar] = {}
        self._state_send_elapsed = 0.0
        self._state_send_interval = 1.0 / 25.0
        self.render.hide()

        self.taskMgr.add(self.game_loop, "GameLoopTask")
        self.taskMgr.add(self.interface_loop, "InterfaceTask")

    def _on_panda_button_down(self, button: str) -> None:
        if self.input_diagnostics:
            print(f"[input-debug] Panda raw button down: {button!r}")
        interface = getattr(self, "interface", None)
        if interface is not None:
            interface.queue_raw_room_key(button)

    def _log_keystroke(self, character: str) -> None:
        print(f"[input-debug] Panda raw keystroke: {character!r}")

    def init_camera(self) -> None:
        """Disable Panda's default mouse camera and parent the chase camera to render."""
        self.disableMouse()
        self.camera.reparentTo(self.render)

    def init_input(self) -> None:
        """Bind continuous controls separately from edge-triggered actions."""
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

    def _on_window_event(self, window) -> None:
        if window != self.win:
            return
        if not window.getProperties().getForeground():
            for key in self.key_map:
                self.key_map[key] = False
            self.set_rmb(False)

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
        """Switch between captured relative mouse look and the normal cursor mode."""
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
        """Snap the local car to the nearest surface found by its downward ray."""
        self.c_traveler.traverse(self.render)

        if self.c_queue.getNumEntries() > 0:
            self.c_queue.sortEntries()
            entry = self.c_queue.getEntry(0)
            ground_z = entry.getSurfacePoint(self.render).getZ()
            self.player.model.setZ(ground_z)


    def update_camera(self, dt: float) -> None:
        """Position the chase camera behind the car, with a damped drift offset."""
        import math
        pos = self.player.get_pos()

        cam_dist = 14.0
        cam_height = 3.5

        if self.key_map["rmb"]:
            heading_rad = math.radians(self.player.camera_heading)
            pitch_rad = math.radians(self.player.camera_pitch)

            cam_x = pos.getX() - cam_dist * math.sin(heading_rad) * math.cos(pitch_rad)
            cam_y = pos.getY() - cam_dist * math.cos(heading_rad) * math.cos(pitch_rad)
            cam_z = pos.getZ() + cam_dist * math.sin(pitch_rad) + 1.0
        else:
            vel = self.player.velocity_vec
            car_heading = self.player.model.getH()

            target_drift_angle = 0.0
            if vel.length() > 2.0:
                vel_heading = math.degrees(math.atan2(-vel.getX(), vel.getY()))
                drift_error = (vel_heading - car_heading + 180) % 360 - 180

                if abs(drift_error) < 60.0:
                    target_drift_angle = drift_error * 0.6

            self.camera_drift_offset += (target_drift_angle - self.camera_drift_offset) * 4.0 * dt

            heading_rad = math.radians(car_heading + self.camera_drift_offset)

            cam_x = pos.getX() + cam_dist * math.sin(heading_rad)
            cam_y = pos.getY() - cam_dist * math.cos(heading_rad)
            cam_z = pos.getZ() + cam_height

        self.camera.setPos(cam_x, cam_y, cam_z)
        target = Vec3(pos.getX(), pos.getY(), pos.getZ() + 1)
        self.camera.lookAt(target, Vec3(0, 0, 1))

    def game_loop(self, task: Task) -> int:
        """Poll controls and update physics and visuals once per Panda3D frame."""
        if not self.gameplay_active:
            return task.cont

        self._poll_input()
        dt = self.clock.getDt()

        # Multiplayer motion is simulated by the server; Character remains the
        # single-player physics implementation and receives server snapshots below.
        if not self.interface.room_ready and not self.interface.race_over:
            self.player.movement(self.key_map, dt)
        self.player.mouse_look(self.key_map, dt)
        if not self.interface.room_ready and not self.interface.race_over:
            self.ground_collision()
        self.update_camera(dt)
        self._update_remote_cars(dt)
        self._send_local_car_state(dt)

        self.interface.update_speedometer(self.player.speed, self.player.gear, self.key_map["clutch"])

        return task.cont

    def interface_loop(self, task):
        """Drain queued UI and network events outside the network worker thread."""
        self.interface.update()
        self._process_network_game_events()
        return task.cont

    def _process_network_game_events(self) -> None:
        """Apply queued server events to Panda nodes on the game thread only."""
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
                    # Reconcile the local visual to the authoritative server result.
                    self.player.model.setPos(state["x"], state["y"], state["z"])
                    self.player.model.setH(state["heading"])
                    self.player.speed = state["speed"]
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

    def _send_local_car_state(self, dt: float) -> None:
        """Sample controls at a fixed rate; the server computes multiplayer motion."""
        if not self.interface.room_ready or not self.interface.race_started:
            self._state_send_elapsed = 0.0
            return

        self._state_send_elapsed += max(dt, 0.0)
        if self._state_send_elapsed < self._state_send_interval:
            return
        self._state_send_elapsed %= self._state_send_interval

        # Controls are sampled at 25 Hz; no client-supplied position is accepted.
        controls = {name: bool(self.key_map.get(name, False)) for name in (
            "forward", "backward", "left", "right", "handbrake", "clutch"
        )}
        controls.update(gear=self.player.gear, engine_on=self.player.engine_on)
        self.interface.send_car_controls(controls)

    def _remove_remote_car(self, player_id: str) -> None:
        remote_car = self.remote_cars.pop(player_id, None)
        if remote_car is not None:
            remote_car.destroy()

    def _clear_remote_cars(self) -> None:
        """Destroy opponent models after leaving a room or losing its connection."""
        for remote_car in self.remote_cars.values():
            remote_car.destroy()
        self.remote_cars.clear()
