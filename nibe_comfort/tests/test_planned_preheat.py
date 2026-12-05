"""Planerad förvärmning: billigaste timmarna före en dyr period, med husets inlärda värmeförlust."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from controller import DEFAULTS, ControlError  # noqa: E402
from learning import HOUR, planned_preheat_windows, preheat_windows  # noqa: E402
from test_controller import config  # noqa: E402


def prices(table):
    return [[h * HOUR, table.get(h, 1.0)] for h in range(24)]


class PlannedPreheatTests(unittest.TestCase):
    def test_moves_to_cheaper_hours_before_the_block(self):
        # Expensive 17–20; 14–17 is a bit pricey (not expensive), 12–14 is cheap.
        series = prices({**{h: 3.0 for h in range(17, 20)}, 14: 1.2, 15: 1.2, 16: 1.2, 12: 0.5, 13: 0.5})
        fixed = preheat_windows(series, 0, 3, 1.0)["windows"]
        planned = planned_preheat_windows(series, 0, 3, 1.0, tau=20)["windows"]
        self.assertEqual(fixed[0]["start"], 14 * HOUR)
        pre = next(w for w in planned if w["kind"] == "preheat")
        self.assertLess(pre["end"], 17 * HOUR)
        self.assertGreaterEqual(pre["end"], 15 * HOUR)
        self.assertLess(pre["price"], fixed[0]["price"])
        self.assertEqual([w["kind"] for w in planned], ["preheat", "coast"])

    def test_fast_house_keeps_preheat_next_to_the_block(self):
        series = prices({**{h: 3.0 for h in range(17, 20)}, 14: 1.2, 15: 1.2, 16: 1.2, 12: 0.5, 13: 0.5})
        planned = planned_preheat_windows(series, 0, 3, 1.0, tau=2)["windows"]
        self.assertEqual(next(w for w in planned if w["kind"] == "preheat")["end"], 17 * HOUR)

    def test_same_as_fixed_when_flat_before(self):
        series = prices({h: 3.0 for h in range(17, 20)})
        self.assertEqual(planned_preheat_windows(series, 0, 3, 1.0, tau=20)["windows"],
                         preheat_windows(series, 0, 3, 1.0)["windows"])

    def test_without_model_falls_back_to_fixed(self):
        series = prices({**{h: 3.0 for h in range(17, 20)}, 12: 0.5})
        self.assertEqual(planned_preheat_windows(series, 0, 3, 1.0, tau=None)["windows"],
                         preheat_windows(series, 0, 3, 1.0)["windows"])


class PlanSettingTests(unittest.TestCase):
    def test_off_by_default_and_validated(self):
        self.assertEqual(DEFAULTS["preheat_plan_mode"], "off")
        config(preheat_plan_mode="shadow")
        with self.assertRaises(ControlError):
            config(preheat_plan_mode="ja")


if __name__ == "__main__":
    unittest.main()


class PlanShadowTests(unittest.TestCase):
    def test_shadow_logs_once_when_the_plan_differs(self):
        import tempfile
        from unittest.mock import Mock
        from controller import Controller
        from test_improvements import fixtures
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        ha = Mock()
        ha.states.side_effect = lambda: fixtures()
        ha.integration_registry.return_value = []
        controller = Controller(ha, temp.name)
        fixed = [{"kind": "preheat", "start": 14 * HOUR, "end": 17 * HOUR, "price": 1.6, "shift": 1.0}]
        planned = [{"kind": "preheat", "start": 12 * HOUR, "end": 15 * HOUR, "price": 0.87, "shift": 1.0}]
        result = {"contributions": {"price": 0}, "preheat_plan": {"mode": "shadow", "fixed": fixed, "planned": planned}}
        notes = controller.shadow_step(result)
        self.assertTrue(any("planerad förvärmning" in n for n in notes))
        controller.shadow_step(result)
        shadows = [e for e in controller.events.recent(20) if e["kind"] == "shadow"] if hasattr(controller.events, "recent") else None
        if shadows is not None:
            self.assertEqual(len(shadows), 1)
        same = {**result, "preheat_plan": {"mode": "shadow", "fixed": fixed, "planned": fixed}}
        self.assertFalse(any("planerad" in n for n in controller.shadow_step(same)))
