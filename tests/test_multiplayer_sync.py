import socket
import threading
import time
import unittest
from queue import Empty
from types import SimpleNamespace
from typing import Any

import uvicorn
from panda3d.core import NodePath, PandaNode

from client.game.remote_car import RemoteCar
from client.network import NetworkClient
from server.main import app
from server.game.car_simulator import CarSimulator


class RemoteCarInterpolationTest(unittest.TestCase):
    def test_interpolates_position_heading_and_speed_and_destroys_node(self) -> None:
        render = NodePath(PandaNode("render"))
        game = SimpleNamespace(render=render, loader=SimpleNamespace(
            loadModel=lambda _path: NodePath(PandaNode("car-model"))
        ))
        car = RemoteCar(game, "remote-player")
        car.set_target_state(10.0, 5.0, 2.0, 350.0, 20.0)

        for _ in range(30):
            car.update(1.0 / 25.0)

        position = car.node.getPos(render)
        self.assertAlmostEqual(position.getX(), 10.0, delta=0.1)
        self.assertAlmostEqual(position.getY(), 5.0, delta=0.1)
        self.assertAlmostEqual(position.getZ(), 2.0, delta=0.1)
        heading_error = (car.node.getH(render) - 350.0 + 180.0) % 360.0 - 180.0
        self.assertAlmostEqual(heading_error, 0.0, delta=0.2)
        self.assertAlmostEqual(car.speed, 20.0, delta=0.1)

        car.destroy()
        self.assertTrue(car.node.isEmpty())


class WebSocketCarStateRelayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        cls.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        cls.listener.bind(("127.0.0.1", 0))
        cls.listener.listen(128)
        cls.port = cls.listener.getsockname()[1]
        cls.server = uvicorn.Server(
            uvicorn.Config(app, log_level="critical", lifespan="off")
        )
        cls.server_thread = threading.Thread(
            target=cls.server.run,
            kwargs={"sockets": [cls.listener]},
            daemon=True,
        )
        cls.server_thread.start()
        deadline = time.monotonic() + 8.0
        while not cls.server.started and time.monotonic() < deadline:
            time.sleep(0.02)
        if not cls.server.started:
            cls.server.should_exit = True
            cls.server_thread.join(timeout=3.0)
            cls.listener.close()
            raise RuntimeError("Test WebSocket server failed to start")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.should_exit = True
        cls.server_thread.join(timeout=5.0)
        cls.listener.close()

    @staticmethod
    def _wait_for(
        client: NetworkClient, expected_type: str, timeout: float = 8.0
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                message = client.get_message(timeout=0.2)
            except Empty:
                continue
            if message.get("type") == expected_type:
                return message
        raise AssertionError(f"Timed out waiting for {expected_type}")

    def test_create_join_state_relay_validation_and_disconnect(self) -> None:
        uri = f"ws://127.0.0.1:{self.port}/ws/rooms"
        host = NetworkClient(uri)
        guest = NetworkClient(uri)
        try:
            self.assertTrue(host.connect())
            self.assertEqual(self._wait_for(host, "NETWORK_CONNECTED")["type"], "NETWORK_CONNECTED")
            self.assertTrue(host.send_message({"action": "CREATE"}))
            created = self._wait_for(host, "ROOM_CREATED")
            self.assertEqual(len(created["room_id"]), 5)

            self.assertTrue(guest.connect())
            self.assertEqual(self._wait_for(guest, "NETWORK_CONNECTED")["type"], "NETWORK_CONNECTED")
            self.assertTrue(guest.send_message({
                "action": "JOIN", "room_id": created["room_id"]
            }))
            joined = self._wait_for(guest, "ROOM_JOINED")
            self.assertEqual(joined["state"], "READY")
            self.assertEqual(joined["other_player_ids"], [created["player_id"]])
            joined_host = self._wait_for(host, "PLAYER_JOINED")
            self.assertEqual(joined_host["player_id"], joined["player_id"])

            controls = {"forward": True, "backward": False, "left": False,
                        "right": False, "handbrake": False, "clutch": False,
                        "gear": 1, "engine_on": True}
            self.assertTrue(host.send_message({"action": "CAR_CONTROLS", "controls": controls}))
            relayed = self._wait_for(guest, "CAR_STATE")
            self.assertEqual(relayed["player_id"], created["player_id"])
            self.assertGreaterEqual(relayed["state"]["speed"], 0.0)
            self.assertTrue(host.send_message({
                "action": "CAR_CONTROLS",
                "controls": {"gear": 99},
            }))
            error = self._wait_for(host, "ERROR")
            self.assertEqual(error["code"], "INVALID_CAR_CONTROLS")

            guest.disconnect(timeout=3.0)
            left = self._wait_for(host, "PLAYER_LEFT")
            self.assertEqual(left["player_id"], joined["player_id"])
        finally:
            host.disconnect(timeout=3.0)
            guest.disconnect(timeout=3.0)


class CarSimulatorTest(unittest.TestCase):
    def test_server_integrates_motion_from_controls(self) -> None:
        car = CarSimulator()
        controls = {"gear": 1, "engine_on": True, "forward": True}
        first = car.update(controls, 0.05)
        second = car.update(controls, 0.05)
        self.assertGreater(second["speed"], first["speed"])
        self.assertGreater(second["y"], first["y"])
        self.assertAlmostEqual(second["x"], 0.0)


if __name__ == "__main__":
    unittest.main()
