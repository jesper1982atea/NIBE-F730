"""Kamin: inlärd normal uppvärmningstakt som andra signal när jämförelserummen också värms (öppen planlösning)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fireplace import empty_state, update, validate_state  # noqa: E402
from learning import normal_rise  # noqa: E402
from test_controller import config  # noqa: E402

HOUR = 3600


class NormalRiseDetectionTests(unittest.TestCase):
    def setUp(self):
        self.cfg = config(fireplace_enabled=True, fireplace_rooms=["sensor.living"])

    def run_fire(self, rise_local, rise_other, normal=None):
        state = empty_state()
        phases = []
        for minute in range(0, 181, 5):
            gain = max(0, minute - 60) / 60
            readings = [{"entity_id": "sensor.living", "temperature": 21 + gain * rise_local, "error": None},
                        {"entity_id": "sensor.bedroom", "temperature": 21 + gain * rise_other, "error": None}]
            state, result, _ = update(state, self.cfg, readings, minute * 60, normal_rise=normal)
            validate_state(state)
            phases.append(result["phase"])
        return phases

    def test_open_plan_fire_is_missed_without_normal_rise(self):
        # Living room +1.2 °C/h, the open kitchen +0.8 °C/h: the difference never reaches 0.5 °C.
        self.assertNotIn("active", self.run_fire(1.2, 0.8))

    def test_open_plan_fire_is_found_with_learned_normal_rise(self):
        self.assertIn("active", self.run_fire(1.2, 0.8, normal=0.4))

    def test_whole_house_warming_is_not_a_fire(self):
        # Everything rises together (sun, heat pump): the fireplace room must lead by 0.2 °C.
        self.assertNotIn("active", self.run_fire(1.0, 1.0, normal=0.3))

    def test_heat_pump_speed_is_not_a_fire(self):
        self.assertNotIn("active", self.run_fire(0.5, 0.2, normal=0.4))


class NormalRiseLearningTests(unittest.TestCase):
    def test_ninety_fifth_percentile_of_hourly_rise(self):
        indoor = {k * HOUR: 20 + 0.01 * k for k in range(200)}
        for k in range(0, 200, 20):
            indoor[k * HOUR] += 0.3  # occasional quicker hours
        value = normal_rise(indoor)
        self.assertGreaterEqual(value, 0.2)
        self.assertLessEqual(value, 1.0)

    def test_needs_enough_hours_and_clamps(self):
        self.assertIsNone(normal_rise({k * HOUR: 20.0 for k in range(10)}))
        self.assertEqual(normal_rise({k * HOUR: 20.0 for k in range(200)}), 0.2)
        self.assertEqual(normal_rise({k * HOUR: 20.0 + (3 * k if k % 2 else 0) for k in range(200)}), 1.0)


if __name__ == "__main__":
    unittest.main()
