import socket
import threading
import time
import unittest
import os
import asyncio
from queue import Empty
from types import SimpleNamespace
from typing import Any

import uvicorn
import websockets
from panda3d.core import NodePath, PandaNode

from client.game.remote_car import RemoteCar
from client.network import NetworkClient
from server.security.tokens import create_access_token

from server.main import app
from server.game.car_simulator import CarSimulator
from server.game.race_session import RacePhase, RaceSession
from server.game.race_track import START_GATE, TRACK_CHECKPOINTS
from server.game.race_track import CheckpointGate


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
        cls.previous_jwt_secret = os.environ.get("JWT_SECRET_KEY")
        os.environ["JWT_SECRET_KEY"] = "test-only-secret-key-with-at-least-32-chars"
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
        if cls.previous_jwt_secret is None:
            os.environ.pop("JWT_SECRET_KEY", None)
        else:
            os.environ["JWT_SECRET_KEY"] = cls.previous_jwt_secret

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
        host_token, _ = create_access_token(1001)
        guest_token, _ = create_access_token(1002)
        host = NetworkClient(uri, auth_token=host_token)
        guest = NetworkClient(uri, auth_token=guest_token)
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

            self.assertTrue(host.send_message({"action": "READY"}))
            self.assertTrue(guest.send_message({"action": "READY"}))
            self._wait_for(host, "RACE_STARTED", timeout=8.0)
            self._wait_for(guest, "RACE_STARTED", timeout=8.0)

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
            race_result = self._wait_for(host, "RACE_FINISHED")
            self.assertEqual(race_result["winner_id"], created["player_id"])
            self.assertEqual(race_result["reason"], "opponent_disconnected")
            left = self._wait_for(host, "PLAYER_LEFT")
            self.assertEqual(left["player_id"], joined["player_id"])
        finally:
            host.disconnect(timeout=3.0)
            guest.disconnect(timeout=3.0)

    def test_websocket_rejects_missing_and_invalid_tokens(self) -> None:
        uri = f"ws://127.0.0.1:{self.port}/ws/rooms"

        async def open_without_token() -> None:
            async with websockets.connect(uri):
                self.fail("Unauthenticated WebSocket was accepted")

        async def open_with_invalid_token() -> None:
            async with websockets.connect(
                uri,
                additional_headers={"Authorization": "Bearer invalid-token"},
            ):
                self.fail("Invalid JWT was accepted")

        with self.assertRaises(websockets.exceptions.InvalidStatus):
            asyncio.run(open_without_token())
        with self.assertRaises(websockets.exceptions.InvalidStatus):
            asyncio.run(open_with_invalid_token())


class CarSimulatorTest(unittest.TestCase):
    def test_server_integrates_motion_from_controls(self) -> None:
        car = CarSimulator()
        controls = {"gear": 1, "engine_on": True, "forward": True}
        first = car.update(controls, 0.05)
        second = car.update(controls, 0.05)
        self.assertGreater(second["speed"], first["speed"])
        self.assertGreater(second["y"], first["y"])
        self.assertAlmostEqual(second["x"], 0.0)

    def test_server_abilities_change_authoritative_state_and_are_one_per_lap(self) -> None:
        car = CarSimulator(x=12.0, y=-4.0, heading=90.0)
        nitro = car.use_ability("nitro")
        self.assertEqual(nitro, {"x": 12.0, "y": -4.0, "z": car.z})
        self.assertEqual(car.nitro_timer, 3.5)
        self.assertIsNone(car.use_ability("coolant"))

        car.ability_used_this_lap = False
        car.overheat_level = 75.0
        car.is_overheated = True
        car.use_ability("coolant")
        self.assertEqual(car.overheat_level, 0.0)
        self.assertEqual(car.coolant_timer, 3.0)

        car.ability_used_this_lap = False
        car.checkpoint_x, car.checkpoint_y, car.checkpoint_heading = 3.0, 7.0, 180.0
        car.x, car.y = 100.0, 100.0
        car.use_ability("pitstop")
        self.assertEqual((car.x, car.y, car.heading), (3.0, 7.0, 180.0))

    def test_server_returns_off_track_car_to_checkpoint_after_timeout(self) -> None:
        car = CarSimulator(
            x=50.0, y=50.0, heading=45.0,
            checkpoint_x=12.0, checkpoint_y=-4.0, checkpoint_heading=90.0,
            engine_on=True,
        )
        state = car.update({"off_track": True, "engine_on": True}, 0.1)
        self.assertFalse(state["engine_on"])
        for _ in range(60):
            state = car.update({"off_track": True, "engine_on": False}, 0.1)
            if state["recovered"]:
                break
        self.assertEqual((state["x"], state["y"], state["heading"]), (12.0, -4.0, 90.0))
        self.assertFalse(state["is_off_track"])
        self.assertTrue(state["recovered"])
        state = car.update({"off_track": False, "engine_on": True, "gear": 1}, 0.1)
        self.assertTrue(state["engine_on"])

    def test_off_track_locks_engine_until_car_returns_to_track(self) -> None:
        car = CarSimulator(engine_on=True, checkpoint_x=1.0, checkpoint_y=2.0)
        state = car.update({"off_track": True, "engine_on": True}, 0.1)
        self.assertFalse(state["engine_on"])
        state = car.update({"off_track": True, "engine_on": True}, 0.1)
        self.assertFalse(state["engine_on"])
        state = car.update({"off_track": False, "engine_on": True}, 0.1)
        self.assertTrue(state["engine_on"])

    def test_car_collision_separates_both_authoritative_simulators(self) -> None:
        first = CarSimulator(x=0.0, y=0.0, velocity_x=1.0)
        second = CarSimulator(x=1.0, y=0.0, velocity_x=-1.0)
        self.assertTrue(first.resolve_collision(second))
        self.assertGreaterEqual(second.x - first.x, 2.4 - 1e-6)
        self.assertLess(first.velocity_x, 1.0)
        self.assertGreater(second.velocity_x, -1.0)

    def test_off_track_recovery_uses_fixed_center_of_road_checkpoint(self) -> None:
        car = CarSimulator(x=8.0, y=4.0, heading=20.0)
        car.update({"off_track": False}, 0.05)
        self.assertEqual((car.checkpoint_x, car.checkpoint_y), (0.0, 0.0))
        car.x, car.y = 90.0, 90.0
        for _ in range(60):
            state = car.update({"off_track": True}, 0.1)
            if state["recovered"]:
                break
        self.assertEqual((state["x"], state["y"]), (0.0, 0.0))


class RaceSessionTest(unittest.TestCase):
    @staticmethod
    def _new_race() -> RaceSession:
        # A compact clockwise test circuit with explicit server-side gates.
        gates = (
            CheckpointGate("north", 0, 10, 0, 1, 5),
            CheckpointGate("east", 10, 10, 1, 0, 5),
            CheckpointGate("south", 10, 0, 0, -1, 5),
            CheckpointGate("west", 0, 0, -1, 0, 5),
        )
        start = CheckpointGate("start", 0, 0, 0, 1, 5)
        race = RaceSession(gates, start)
        race.add_player("p1")
        race.add_player("p2")
        assert race.mark_ready("p1") is False
        assert race.mark_ready("p2") is True
        assert race.begin_countdown()
        assert race.start({"p1": (0, -1), "p2": (0, -1)})
        return race

    @staticmethod
    def _cross(race: RaceSession, p: str, a: tuple[float, float], b: tuple[float, float]):
        return race.update_position(p, *a), race.update_position(p, *b)

    def _complete_lap(self, race: RaceSession, y_start: float = 1.0):
        # Start line, then all four gates in order, then start line again.
        if y_start < 0:
            self._cross(race, "p1", (0, -1), (0, 1))
        self._cross(race, "p1", (0, 9), (0, 11))
        self._cross(race, "p1", (9, 10), (11, 10))
        self._cross(race, "p1", (10, 1), (10, -1))
        self._cross(race, "p1", (1, 0), (-1, 0))
        return self._cross(race, "p1", (-1, -1), (-1, 1))[-1]

    def test_requires_ordered_checkpoints_and_finishes_after_three_laps(self) -> None:
        race = self._new_race()
        # Repeated start/finish line crossings alone must never count a lap.
        for _ in range(6):
            race.update_position("p1", 0, -1)
            race.update_position("p1", 0, 1)
        self.assertEqual(race.laps["p1"], 0)

        for expected_lap in range(1, RaceSession.LAPS_TO_FINISH):
            result = self._complete_lap(race)
            self.assertEqual(result["type"], "LAP_COMPLETED")
            self.assertEqual(result["lap"], expected_lap)
        self.assertEqual(race.laps["p1"], 2)
        result = self._complete_lap(race)
        self.assertEqual(result["type"], "RACE_FINISHED")
        self.assertEqual(result["winner_id"], "p1")
        self.assertEqual(result["reason"], "completed")
        self.assertEqual(race.phase, RacePhase.FINISHED)

    def test_disconnect_during_race_awards_surviving_player(self) -> None:
        race = self._new_race()
        result = race.disconnect("p2")
        self.assertEqual(result["winner_id"], "p1")
        self.assertEqual(result["reason"], "opponent_disconnected")
        self.assertEqual(race.phase, RacePhase.FINISHED)

    def test_imported_track_gates_count_only_complete_ordered_laps(self) -> None:
        # Exercise the actual imported-track gates by crossing each one in sequence.
        race = RaceSession()
        race.add_player("p1")
        race.add_player("p2")
        race.mark_ready("p1")
        race.mark_ready("p2")
        self.assertTrue(race.begin_countdown())
        self.assertTrue(race.start({"p1": (15.0, -5.0), "p2": (15.0, 5.0)}))

        # The cars launch toward negative X across the new track's start line.
        launch = race.update_position("p1", -1.0, -5.0)
        self.assertEqual(launch["type"], "LAP_STARTED")

        for expected_lap in range(1, RaceSession.LAPS_TO_FINISH + 1):
            for gate in TRACK_CHECKPOINTS:
                # Points on either side of each gate simulate the server's swept crossing check.
                start = (gate.x - gate.normal_x * 10, gate.y - gate.normal_y * 10)
                end = (gate.x + gate.normal_x * 10, gate.y + gate.normal_y * 10)
                race.update_position("p1", *start)
                race.update_position("p1", *end)

            before_start = (START_GATE.x - START_GATE.normal_x, START_GATE.y)
            after_start = (START_GATE.x + START_GATE.normal_x, START_GATE.y)
            race.update_position("p1", *before_start)
            result = race.update_position("p1", *after_start)
            if expected_lap < RaceSession.LAPS_TO_FINISH:
                self.assertEqual(result["type"], "LAP_COMPLETED")
                self.assertEqual(result["lap"], expected_lap)
                self.assertEqual(race._checkpoint_index["p1"], 0)
                self.assertEqual(result["next_checkpoint"], TRACK_CHECKPOINTS[0].name)
            else:
                self.assertEqual(result["type"], "RACE_FINISHED")
                self.assertEqual(result["winner_id"], "p1")

    def test_imported_track_checkpoint_zones_count_lap_without_gate_heading_match(self) -> None:
        race = RaceSession()
        race.add_player("p1")
        race.add_player("p2")
        race.mark_ready("p1")
        race.mark_ready("p2")
        self.assertTrue(race.begin_countdown())
        self.assertTrue(race.start({"p1": (15.0, -5.0), "p2": (15.0, 5.0)}))
        self.assertEqual(race.update_position("p1", -1.0, -5.0)["type"], "LAP_STARTED")

        for expected_lap in range(1, RaceSession.LAPS_TO_FINISH + 1):
            for gate in TRACK_CHECKPOINTS:
                # Enter the radius zone diagonally so checkpoint progress no longer
                # depends on matching an approximate gate normal from the map.
                result = race.update_position("p1", gate.x - 45.0, gate.y - 45.0)
                if result is None:
                    result = race.update_position("p1", gate.x + 45.0, gate.y + 45.0)
                self.assertEqual(result["type"], "CHECKPOINT")

            race.update_position("p1", 1.0, 0.0)
            result = race.update_position("p1", -1.0, 0.0)
            if expected_lap < RaceSession.LAPS_TO_FINISH:
                self.assertEqual(result["type"], "LAP_COMPLETED")
                self.assertEqual(result["lap"], expected_lap)
            else:
                self.assertEqual(result["type"], "RACE_FINISHED")
                self.assertEqual(result["winner_id"], "p1")


if __name__ == "__main__":
    unittest.main()
