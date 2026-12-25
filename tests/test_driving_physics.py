"""Focused checks for the shared solo and multiplayer driving equations."""

import unittest

from server.game.car_simulator import CarSimulator
from shared.driving_physics import (
    DrivingMotionInput,
    DrivingMotionState,
    advance_driving_motion,
)


class SharedDrivingPhysicsTest(unittest.TestCase):
    def test_server_uses_shared_character_steering_and_grip_equations(self) -> None:
        car = CarSimulator(speed=20.0, gear=3, engine_on=True)
        controls = {
            "gear": 3,
            "engine_on": True,
            "forward": True,
            "left": True,
        }
        expected = advance_driving_motion(
            DrivingMotionState(speed=20.0),
            DrivingMotionInput(gear=3, engine_on=True, forward=True, left=True),
            0.05,
        ).state

        actual = car.update(controls, 0.05)

        self.assertAlmostEqual(actual["speed"], expected.speed)
        self.assertAlmostEqual(actual["heading"], expected.heading)
        self.assertAlmostEqual(actual["x"], expected.x)
        self.assertAlmostEqual(actual["y"], expected.y)
        self.assertGreater(car.steer_angle, 0.0)
        self.assertGreater(car.yaw_rate, 0.0)

    def test_server_handbrake_matches_character_deceleration(self) -> None:
        car = CarSimulator(speed=20.0)

        state = car.update({"handbrake": True}, 0.1)

        # Character applies its handbrake drag and the normal coasting drag.
        self.assertAlmostEqual(state["speed"], 18.95)

    def test_off_track_drag_is_shared_with_the_solo_character(self) -> None:
        road_car = CarSimulator(speed=30.0)
        off_track_car = CarSimulator(speed=30.0)

        road_state = road_car.update({"off_track": False}, 0.1)
        off_track_state = off_track_car.update({"off_track": True}, 0.1)

        self.assertAlmostEqual(road_state["speed"], 29.4)
        self.assertAlmostEqual(off_track_state["speed"], 27.4)

    def test_shared_motion_keeps_server_checkpoint_recovery_stable(self) -> None:
        car = CarSimulator(
            x=50.0,
            y=50.0,
            heading=45.0,
            checkpoint_x=-12.0,
            checkpoint_y=-4.0,
            checkpoint_heading=90.0,
            speed=20.0,
        )

        state = car.update({"off_track": True}, 0.1)
        for _ in range(60):
            if state["recovered"]:
                break
            state = car.update({"off_track": True}, 0.1)

        self.assertTrue(state["recovered"])
        self.assertEqual((state["x"], state["y"], state["heading"]), (-12.0, -4.0, 90.0))
        self.assertEqual(state["speed"], 0.0)
        self.assertFalse(state["is_off_track"])


if __name__ == "__main__":
    unittest.main()
