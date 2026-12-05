"""Elpatronen: efter att varmvattenskyddet släppt begränsningen får laddningen bli klar innan den begränsas igen."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from controller import AUX_HOT_WATER_REFILL  # noqa: E402
from test_robustness import AuxLimitTests  # noqa: E402


class AuxRefillTests(AuxLimitTests):
    def lift_by_guard(self):
        self.step("7.1 kW", level="expensive", charge=41.0, top=48.0)
        self.step("2.0 kW", level="expensive", charge=37.5, now=10_060.0)
        self.step("7.1 kW", level="expensive", charge=37.5, now=10_200.0)
        self.step("7.1 kW", level="expensive", charge=37.5, now=10_400.0)
        self.assertFalse(self.controller.aux_limited)
        self.ha.set_select.reset_mock()

    def test_refill_margin_is_six_degrees(self):
        self.assertEqual(AUX_HOT_WATER_REFILL, 6.0)

    def test_no_new_limit_until_the_charge_is_done(self):
        self.lift_by_guard()
        # Two degrees above the guard limit used to start a new limit; now the tank must be refilled.
        report = self.step("7.1 kW", level="expensive", charge=41.0, top=48.0, now=20_000.0)
        self.assertEqual(report["desired"], "7.1 kW")
        self.assertIn("laddas klart", report["reason"])
        self.ha.set_select.assert_not_called()
        report = self.step("7.1 kW", level="expensive", charge=44.5, top=48.0, now=20_600.0)
        self.assertEqual(report["desired"], "2.0 kW")
        self.ha.set_select.assert_called_once_with(self.ADD, "2.0 kW")

    def test_refill_ends_also_when_price_is_no_longer_expensive(self):
        self.lift_by_guard()
        self.step("7.1 kW", level="cheap", charge=45.0, now=20_000.0)
        # A later expensive hour with a normal tank limits with the ordinary margin again.
        self.step("7.1 kW", level="expensive", charge=41.0, top=48.0, now=30_000.0)
        self.ha.set_select.assert_called_once_with(self.ADD, "2.0 kW")


# Only the refill tests run here; the inherited ones already run in test_robustness.
for _name in [n for n in vars(AuxLimitTests) if n.startswith("test_")]:
    setattr(AuxRefillTests, _name, None)
del AuxLimitTests

if __name__ == "__main__":
    unittest.main()
