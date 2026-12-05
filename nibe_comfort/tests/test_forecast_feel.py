"""Vind och sol i väderframförhållningen (idé från NibePilot)."""

import sys
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from controller import forecast_effect
from insights import Insights, felt_temperature
from test_controller import config, entity

NOW = 1_800_000_000.0


class FeltTemperatureTests(unittest.TestCase):
    def test_calm_cloudy_is_the_thermometer(self):
        self.assertEqual(felt_temperature({"temperature": -5, "wind_speed": 2, "condition": "cloudy"}), -5)
        self.assertEqual(felt_temperature({"temperature": -5, "condition": "cloudy"}), -5)

    def test_wind_counts_half_the_wind_chill(self):
        # SMHI wind chill at -5 °C and 30 km/h is about -12.5 °C; half the drop is about -3.8.
        felt = felt_temperature({"temperature": -5, "wind_speed": 30, "condition": "cloudy"})
        self.assertAlmostEqual(felt, -8.8, delta=0.2)

    def test_no_wind_chill_above_ten_degrees(self):
        self.assertEqual(felt_temperature({"temperature": 12, "wind_speed": 40, "condition": "rainy"}), 12)

    def test_sun_by_day_not_at_night(self):
        self.assertEqual(felt_temperature({"temperature": 0, "condition": "sunny"}), 2.0)
        self.assertEqual(felt_temperature({"temperature": 0, "condition": "partlycloudy"}), 1.0)
        self.assertEqual(felt_temperature({"temperature": 0, "condition": "clear-night"}), 0)


class ForecastWindTests(unittest.TestCase):
    def forecast(self, unit, wind):
        ha = Mock()
        ha.states.return_value = [entity("weather.smhi_home", "cloudy", supported_features=3,
                                         temperature_unit="°C", wind_speed_unit=unit)]
        ha.integration_registry.return_value = [{"entity_id": "weather.smhi_home", "platform": "smhi"}]
        ha.request.return_value = {"service_response": {"weather.smhi_home": {"forecast": [
            {"datetime": datetime.fromtimestamp(time.time() + 3600, timezone.utc).isoformat(), "temperature": -2,
             "condition": "cloudy", "wind_speed": wind}]}}}
        return Insights(ha).forecast("")["points"][0]["wind_speed"]

    def test_wind_is_read_in_km_per_hour(self):
        self.assertAlmostEqual(self.forecast("m/s", 10), 36.0)
        self.assertAlmostEqual(self.forecast("km/h", 20), 20.0)

    def test_missing_or_odd_wind_is_none(self):
        self.assertIsNone(self.forecast("m/s", None))
        self.assertIsNone(self.forecast("m/s", "blåsigt"))
        self.assertIsNone(self.forecast("furlongs", 5))


class FeelInRuleTests(unittest.TestCase):
    def test_rising_wind_raises_now_only_with_feel(self):
        cfg = config(forecast_mode="shadow", forecast_feel=True, forecast_entity="weather.home")
        raw = [{"timestamp": NOW + h * 3600, "temperature": -5, "condition": "cloudy",
                "wind_speed": 5 if h < 2 else 40} for h in range(-1, 8)]
        felt = {"forecast": [[p["timestamp"], felt_temperature(p)] for p in raw], "forecast_feel": True}
        info = forecast_effect(cfg, felt, NOW, "normal", False)
        self.assertTrue(info["feel"])
        self.assertGreater(info["contribution"], 0)
        self.assertFalse(info["applied"])
        plain = {"forecast": [[p["timestamp"], p["temperature"]] for p in raw]}
        self.assertEqual(forecast_effect(config(forecast_mode="shadow", forecast_entity="weather.home"),
                                         plain, NOW, "normal", False)["contribution"], 0)

    def test_coming_sun_lowers_now(self):
        cfg = config(forecast_mode="on", forecast_feel=True, forecast_entity="weather.home")
        raw = [{"timestamp": NOW + h * 3600, "temperature": 0, "condition": "cloudy" if h < 2 else "sunny"}
               for h in range(-1, 8)]
        info = forecast_effect(cfg, {"forecast": [[p["timestamp"], felt_temperature(p)] for p in raw],
                                     "forecast_feel": True}, NOW, "normal", False)
        self.assertLess(info["contribution"], 0)


if __name__ == "__main__":
    unittest.main()
