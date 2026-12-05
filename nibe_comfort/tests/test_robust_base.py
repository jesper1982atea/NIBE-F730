import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from controller import AUTO_BASE_FIRE_GRACE, AUTO_BASE_WARM_OUTLIER, Controller  # noqa: E402
from test_improvements import config, fixtures  # noqa: E402


class RobustBaseCorrectionTests(unittest.TestCase):
    """Large warm deviations come from heat Comfort does not know about (fire, sun); they must not
    pull the learned base down."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        ha = Mock()
        ha.states.side_effect = lambda: fixtures()
        ha.integration_registry.return_value = []
        self.controller = Controller(ha, self.temp.name)
        self.controller.config = config(enabled=True, auto_base_enabled=True, target_temperature=22)

    def run_for(self, error, seconds, start=0.0):
        step = None
        for k in range(int(seconds // 600) + 1):
            step = self.controller.base_step({"error": error, "control_limit": None}, start + k * 600, True)
        return step

    def test_far_too_warm_does_not_lower_the_base(self):
        self.controller.base_correction["value"] = 0.3
        self.assertEqual(self.run_for(-(AUTO_BASE_WARM_OUTLIER + 0.5), 24 * 3600)["value"], 0.3)

    def test_moderately_warm_still_learns(self):
        self.assertLess(self.run_for(-0.8, 6 * 3600)["value"], 0)

    def test_far_too_cold_still_learns(self):
        self.assertGreater(self.run_for(2.0, 6 * 3600)["value"], 0)

    def test_outlier_flag_is_reported(self):
        self.controller.base_step({"error": -2.0, "control_limit": None}, 0, True)
        report = self.controller.base_step({"error": -2.0, "control_limit": None}, 600, True)
        self.assertTrue(report["outlier"])


class FireGraceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        ha = Mock()
        ha.states.side_effect = lambda: fixtures()
        ha.integration_registry.return_value = []
        self.controller = Controller(ha, self.temp.name)

    def test_candidate_and_active_block_learning(self):
        self.assertTrue(self.controller.fire_allows_base("idle", 0))
        self.assertFalse(self.controller.fire_allows_base("candidate", 0))
        self.assertTrue(self.controller.fire_allows_base("idle", 0))  # a candidate alone starts no grace
        self.assertFalse(self.controller.fire_allows_base("active", 0))

    def test_grace_after_fire_ends(self):
        self.controller.fire_allows_base("active", 1000)
        self.assertFalse(self.controller.fire_allows_base("idle", 1600))
        self.assertFalse(self.controller.fire_allows_base("idle", 1600 + AUTO_BASE_FIRE_GRACE - 700))
        self.assertTrue(self.controller.fire_allows_base("idle", 1600 + AUTO_BASE_FIRE_GRACE + 1))

    def test_grace_is_six_hours(self):
        self.assertEqual(AUTO_BASE_FIRE_GRACE, 6 * 3600)
        self.assertEqual(AUTO_BASE_WARM_OUTLIER, 1.0)


if __name__ == "__main__":
    unittest.main()
