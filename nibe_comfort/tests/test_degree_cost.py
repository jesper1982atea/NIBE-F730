import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from savings import degree_cost

START = datetime(2026, 11, 1).astimezone()


def build(outdoors, kwh_of, price=2.0, inside=21.0):
    daily, indoor, outdoor = [], {}, {}
    for i, out in enumerate(outdoors):
        day = START + timedelta(days=i)
        for h in range(24):
            stamp = int((day + timedelta(hours=h)).timestamp())
            indoor[stamp], outdoor[stamp] = inside, out
        kwh = kwh_of(inside - out)
        daily.append({"period": day.date().isoformat(), "kwh": kwh, "cost": kwh * price, "complete_hours": 24})
    return daily, indoor, outdoor


class DegreeCostTests(unittest.TestCase):
    def test_fit_removes_hot_water_base(self):
        # 2 kWh per degree-day plus 6 kWh hot water every day.
        daily, indoor, outdoor = build([5, 2, 0, -3, -6, 1, 4, -1, -4, 3], lambda d: 2 * d + 6)
        result = degree_cost(daily, indoor, outdoor)
        self.assertEqual(result["method"], "fit")
        self.assertAlmostEqual(result["kwh_per_month"], 60.0, places=1)
        self.assertAlmostEqual(result["cost_per_month"], 120.0, places=1)

    def test_similar_weather_falls_back_to_upper_bound(self):
        daily, indoor, outdoor = build([0, 1, 0, 1, 0, 1, 0, 1], lambda d: 2 * d + 6)
        result = degree_cost(daily, indoor, outdoor)
        self.assertEqual(result["method"], "ratio")
        self.assertGreater(result["kwh_per_month"], 60.0)

    def test_too_few_days_or_mild_weather_gives_nothing(self):
        self.assertIsNone(degree_cost(*build([0, -2], lambda d: 2 * d)))
        self.assertIsNone(degree_cost(*build([18, 19, 17, 18, 19], lambda d: 6)))

    def test_fireplace_and_incomplete_days_are_skipped(self):
        daily, indoor, outdoor = build([5, 2, 0, -3, -6, 1, 4, -1, -4, 3], lambda d: 2 * d + 6)
        daily[3]["kwh"] = 1.0  # a fire kept the pump idle
        daily[5]["complete_hours"] = 10
        fire = {"start": (START + timedelta(days=3, hours=18)).timestamp(),
                "end": (START + timedelta(days=3, hours=23)).timestamp()}
        result = degree_cost(daily, indoor, outdoor, fires=[fire])
        self.assertEqual(result["days"], 8)
        self.assertAlmostEqual(result["kwh_per_month"], 60.0, places=1)

    def test_missing_prices_give_kwh_only(self):
        daily, indoor, outdoor = build([5, 2, 0, -3, -6, 1, 4, -1], lambda d: 2 * d + 6)
        for item in daily:
            item["cost"] = None
        result = degree_cost(daily, indoor, outdoor)
        self.assertIsNone(result["cost_per_month"])
        self.assertIsNotNone(result["kwh_per_month"])


if __name__ == "__main__":
    unittest.main()
