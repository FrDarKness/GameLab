import os
import sys
from direct.showbase.ShowBase import ShowBase
from direct.task.Task import Task
from panda3d.core import WindowProperties, Vec3, ClockObject, Filename, getModelPath
from panda3d.core import ButtonThrower
from panda3d.core import CollisionTraverser, CollisionNode, CollisionRay, CollisionHandlerQueue, CollideMask
from panda3d.core import DirectionalLight, AmbientLight

from .character import Character
from .interface import Interface
from .map import Map
from .remote_car import RemoteCar


class GameMechanics(ShowBase):
    def __init__(self) -> None:
        super().__init__()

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
        self.disableMouse()
        self.camera.reparentTo(self.render)

    def init_input(self) -> None:
        self.key_map = {"forward": False, "backward": False, "left": False, "right": False, "handbrake": False, "clutch": False, "rmb": False}
        self.accept("w", self.set_key, ["forward", True])
        self.accept("w-up", self.set_key, ["forward", False])
        self.accept("s", self.set_key, ["backward", True])
        self.accept("s-up", self.set_key, ["backward", False])
        self.accept("a", self.set_key, ["left", True])
        self.accept("a-up", self.set_key, ["left", False])
        self.accept("d", self.set_key, ["right", True])
        self.accept("d-up", self.set_key, ["right", False])

        self.accept("space", self.set_key, ["handbrake", True])
        self.accept("space-up", self.set_key, ["handbrake", False])

        self.accept("c", self.set_key, ["clutch", True])
        self.accept("c-up", self.set_key, ["clutch", False])

        self.accept("l", self.toggle_car_engine)

        self._gear_keys_held = {"up": False, "down": False}

        self.accept("q", self._on_shift_up_press)
        self.accept("q-up", self._on_shift_up_release)

        self.accept("e", self._on_shift_down_press)
        self.accept("e-up", self._on_shift_down_release)


        self.accept("mouse3", self.set_rmb, [True])
        self.accept("mouse3-up", self.set_rmb, [False])

        self.accept("escape", sys.exit)

    def set_rmb(self, value: bool) -> None:
        self.key_map["rmb"] = value
        props = WindowProperties()
        if value:
            props.setCursorHidden(True)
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
        if not self.gameplay_active or self._gear_keys_held["up"]:
            return
        self._gear_keys_held["up"] = True
        self.player.shift_up(self.key_map.get("clutch", False))

    def _on_shift_up_release(self) -> None:
        self._gear_keys_held["up"] = False

    def _on_shift_down_press(self) -> None:
        if not self.gameplay_active or self._gear_keys_held["down"]:
            return
        self._gear_keys_held["down"] = True
        self.player.shift_down(self.key_map.get("clutch", False))

    def _on_shift_down_release(self) -> None:
        self._gear_keys_held["down"] = False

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
        if not self.gameplay_active:
            return task.cont

        dt = self.clock.getDt()

        self.player.movement(self.key_map, dt)
        self.player.mouse_look(self.key_map, dt)
        self.ground_collision()
        self.update_camera(dt)
        self._update_remote_cars(dt)
        self._send_local_car_state(dt)

        self.interface.update_speedometer(self.player.speed, self.player.gear, self.key_map["clutch"])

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
