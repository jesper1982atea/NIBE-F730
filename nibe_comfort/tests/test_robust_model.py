"""Husmodellen: oförklarad extravärme (missad brasa, sol) tas bort innan modellen anpassas om."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from learning import HOUR, describe, fit, learn, unexplained_hours  # noqa: E402
from test_learning import synthetic_house  # noqa: E402


def with_fires(indoor, every=36, length=5, rise=0.8):
    """Add undetected fires: a quick local rise that fades over the following hours."""
    hot = dict(indoor)
    hours = sorted(hot)
    for start in range(10, len(hours) - length * 3, every):
        for k in range(length * 3):
            extra = rise * min(k + 1, length) if k < length else rise * length * 0.5 ** (k - length + 1)
            hot[hours[start + k]] += extra
    return hot


class RobustModelTests(unittest.TestCase):
    def test_unexplained_heat_is_found(self):
        start, indoor, outdoor, offset = synthetic_house(hours=480)
        hot = with_fires(indoor)
        model = fit(hot, outdoor, offset)
        flagged = unexplained_hours(hot, outdoor, offset, model)
        self.assertGreater(len(flagged), 10)
        clean = unexplained_hours(indoor, outdoor, offset, fit(indoor, outdoor, offset))
        self.assertLess(len(clean), len(flagged) / 3)

    def test_refit_gets_closer_to_the_true_house(self):
        start, indoor, outdoor, offset = synthetic_house(hours=480)
        hot = with_fires(indoor)
        naive = describe(fit(hot, outdoor, offset)["beta"], fit(hot, outdoor, offset)["lag"])
        robust = learn(hot, outdoor, offset, start + 480 * HOUR)
        truth = 10.0
        naive_error = abs((naive or {"time_constant_hours": 999})["time_constant_hours"] - truth)
        self.assertIsNotNone(robust["facts"])
        self.assertLess(abs(robust["facts"]["time_constant_hours"] - truth), naive_error)
        self.assertGreater(robust["unexplained_hours"], 0)
        self.assertIn("oförklarad", robust["message"])

    def test_clean_house_keeps_its_hours(self):
        start, indoor, outdoor, offset = synthetic_house(hours=480)
        result = learn(indoor, outdoor, offset, start + 480 * HOUR)
        self.assertLessEqual(result["unexplained_hours"], 10)
        self.assertIsNotNone(result["normal_rise"])


if __name__ == "__main__":
    unittest.main()
