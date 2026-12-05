"""Ingen förvärmning när huset redan är varmare än förvärmningsmålet."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from controller import Controller  # noqa: E402
from test_improvements import config, fixtures  # noqa: E402

NOW = 1_800_000_000.0
SCHEDULE = {"windows": [{"start": NOW - 600, "end": NOW + 3600, "shift": 1.0, "kind": "preheat"},
                        {"start": NOW + 3600, "end": NOW + 7200, "shift": -1.0, "kind": "coast"}]}


class WarmHousePreheatTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        ha = Mock()
        ha.states.side_effect = lambda: fixtures()
        ha.integration_registry.return_value = []
        self.controller = Controller(ha, self.temp.name)
        self.controller.config = config(enabled=True, target_temperature=21.7, preheat_enabled=True, preheat_degrees=1.0,
                                        price_entity="sensor.price")

    def test_cool_house_preheats(self):
        self.assertEqual(self.controller.preheat(NOW, SCHEDULE, indoor=21.5)["kind"], "preheat")

    def test_unknown_indoor_preheats_as_before(self):
        self.assertEqual(self.controller.preheat(NOW, SCHEDULE)["shift"], 1.0)

    def test_house_already_above_preheat_target_skips(self):
        result = self.controller.preheat(NOW, SCHEDULE, indoor=23.4)
        self.assertEqual((result["kind"], result["shift"]), (None, 0.0))
        self.assertIn("redan varmare", result["note"])

    def test_coast_is_kept_when_warm(self):
        self.assertEqual(self.controller.preheat(NOW + 4000, SCHEDULE, indoor=23.4)["kind"], "coast")


if __name__ == "__main__":
    unittest.main()
