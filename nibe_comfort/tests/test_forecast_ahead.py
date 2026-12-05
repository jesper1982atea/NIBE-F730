"""Väderframförhållning (prognosen några timmar fram) och lägsta gräns vid dyr el."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from controller import ControlError, Controller, evaluate, forecast_effect, forecast_temperature
from test_controller import config, entity

NOW = 1_800_000_000.0
HOUR = 3600


def house(living=21, bedroom=21, price=1, outdoor=0, now=NOW):
    return [
        entity("sensor.living", living, now, unit_of_measurement="°C"),
        entity("sensor.bedroom", bedroom, now, unit_of_measurement="°C"),
        entity("sensor.outdoor", outdoor, now, unit_of_measurement="°C"),
        entity("sensor.price", price, now, unit_of_measurement="SEK/kWh"),
        entity("number.offset", 0, now, min=-10, max=10, step=1),
    ]


def cfg(**overrides):
    return config(price_entity="sensor.price", outdoor_entity="sensor.outdoor", forecast_entity="weather.home",
                  expensive_reduction=2, **overrides)


def falling(degrees, hours=3, start=2.0):
    """Hourly forecast that changes `degrees` over `hours` hours from now (negative = colder)."""
    return [[NOW + h * HOUR, start + degrees * h / hours] for h in range(-1, 13)]


class ForecastTemperatureTests(unittest.TestCase):
    def test_interpolates_between_hours(self):
        points = [[NOW, 0.0], [NOW + HOUR, 2.0]]
        self.assertAlmostEqual(forecast_temperature(points, NOW + HOUR / 2), 1.0)
        self.assertIsNone(forecast_temperature(points, NOW + 3 * HOUR))
        self.assertIsNone(forecast_temperature([], NOW))
        self.assertIsNone(forecast_temperature(points, NOW - HOUR))


class ForecastEffectTests(unittest.TestCase):
    def test_colder_ahead_raises_now(self):
        info = forecast_effect(cfg(forecast_mode="on"), {"forecast": falling(-4)}, NOW, "normal", False)
        self.assertAlmostEqual(info["delta"], 4.0)
        self.assertAlmostEqual(info["contribution"], 1.0)
        self.assertTrue(info["applied"])

    def test_warmer_ahead_lowers_now(self):
        info = forecast_effect(cfg(forecast_mode="on"), {"forecast": falling(4)}, NOW, None, False)
        self.assertAlmostEqual(info["contribution"], -1.0)

    def test_limited_by_max(self):
        info = forecast_effect(cfg(forecast_mode="on"), {"forecast": falling(-12)}, NOW, None, False)
        self.assertAlmostEqual(info["contribution"], 1.5)

    def test_never_raises_during_expensive_hours_or_fireplace(self):
        colder = {"forecast": falling(-4)}
        self.assertEqual(forecast_effect(cfg(forecast_mode="on"), colder, NOW, "expensive", False)["contribution"], 0.0)
        self.assertEqual(forecast_effect(cfg(forecast_mode="on"), colder, NOW, None, True)["contribution"], 0.0)
        warmer = {"forecast": falling(4)}
        self.assertAlmostEqual(forecast_effect(cfg(forecast_mode="on"), warmer, NOW, "expensive", False)["contribution"], -1.0)

    def test_missing_forecast_does_nothing(self):
        info = forecast_effect(cfg(forecast_mode="on"), {}, NOW, None, False)
        self.assertEqual(info["contribution"], 0.0)
        self.assertFalse(info["applied"])
        self.assertTrue(info["note"])
        short = forecast_effect(cfg(forecast_mode="on"), {"forecast": [[NOW, 1.0], [NOW + HOUR, 0.0]]}, NOW, None, False)
        self.assertEqual(short["contribution"], 0.0)
        self.assertTrue(short["note"])

    def test_off_and_shadow(self):
        self.assertFalse(forecast_effect(cfg(), {"forecast": falling(-4)}, NOW, None, False)["applied"])
        shadow = forecast_effect(cfg(forecast_mode="shadow"), {"forecast": falling(-4)}, NOW, None, False)
        self.assertAlmostEqual(shadow["contribution"], 1.0)
        self.assertFalse(shadow["applied"])

    def test_lead_hours_setting(self):
        info = forecast_effect(cfg(forecast_mode="on", forecast_lead_hours=6), {"forecast": falling(-4)}, NOW, None, False)
        self.assertAlmostEqual(info["delta"], 8.0)


class EvaluateForecastTests(unittest.TestCase):
    def test_on_adds_to_desired_offset(self):
        base = evaluate(cfg(), house(), NOW, plan={"forecast": falling(-4)})
        on = evaluate(cfg(forecast_mode="on"), house(), NOW, plan={"forecast": falling(-4)})
        self.assertAlmostEqual(on["desired_offset"] - base["desired_offset"], 1.0)
        self.assertAlmostEqual(on["contributions"]["forecast"], 1.0)
        self.assertEqual(base["contributions"]["forecast"], 0)

    def test_shadow_reports_but_does_not_steer(self):
        base = evaluate(cfg(), house(), NOW, plan={"forecast": falling(-4)})
        shadow = evaluate(cfg(forecast_mode="shadow"), house(), NOW, plan={"forecast": falling(-4)})
        self.assertEqual(shadow["desired_offset"], base["desired_offset"])
        self.assertAlmostEqual(shadow["forecast"]["contribution"], 1.0)

    def test_expensive_hours_with_cold_ahead_do_not_raise(self):
        result = evaluate(cfg(forecast_mode="on"), house(price=3), NOW, plan={"forecast": falling(-4)})
        self.assertEqual(result["contributions"]["forecast"], 0.0)


class ExpensiveFloorTests(unittest.TestCase):
    """Target 21, deadband 0.3, room gain 1.5, expensive reduction 2."""

    def test_without_floor_a_cold_house_cancels_the_reduction_and_heats(self):
        result = evaluate(cfg(), house(20.5, 20.5, price=3), NOW)
        self.assertEqual(result["contributions"]["price"], 0)
        self.assertGreater(result["contributions"]["room"], 0)

    def test_floor_keeps_the_reduction_and_stops_raising_within_one_degree(self):
        result = evaluate(cfg(expensive_floor=1.0), house(20.5, 20.5, price=3), NOW)
        self.assertEqual(result["contributions"]["price"], -2)
        self.assertEqual(result["contributions"]["room"], 0)
        self.assertTrue(result["expensive_floor"]["holding"])
        self.assertAlmostEqual(result["expensive_floor"]["limit"], 20.0)

    def test_below_the_floor_normal_control_returns(self):
        result = evaluate(cfg(expensive_floor=1.0), house(19.8, 19.8, price=3), NOW)
        self.assertEqual(result["contributions"]["price"], 0)
        self.assertGreater(result["contributions"]["room"], 0)
        self.assertFalse(result["expensive_floor"]["holding"])
        self.assertTrue(result["expensive_floor"]["released"])

    def test_hysteresis_after_release(self):
        # Released earlier: 20.1 is above the limit 20.0 but below 20.2, so normal control continues.
        held = evaluate(cfg(expensive_floor=1.0), house(20.1, 20.1, price=3), NOW, floor_released=True)
        self.assertFalse(held["expensive_floor"]["holding"])
        self.assertTrue(held["expensive_floor"]["released"])
        back = evaluate(cfg(expensive_floor=1.0), house(20.25, 20.25, price=3), NOW, floor_released=True)
        self.assertTrue(back["expensive_floor"]["holding"])
        self.assertFalse(back["expensive_floor"]["released"])

    def test_floor_does_nothing_when_price_is_not_expensive(self):
        floor = evaluate(cfg(expensive_floor=1.0), house(20.5, 20.5, price=1), NOW)
        plain = evaluate(cfg(), house(20.5, 20.5, price=1), NOW)
        self.assertEqual(floor["desired_offset"], plain["desired_offset"])
        self.assertFalse(floor["expensive_floor"]["holding"])
        self.assertFalse(floor["expensive_floor"]["released"])

    def test_warm_house_during_expensive_hours_is_unchanged(self):
        floor = evaluate(cfg(expensive_floor=1.0), house(22, 22, price=3), NOW)
        plain = evaluate(cfg(), house(22, 22, price=3), NOW)
        self.assertEqual(floor["desired_offset"], plain["desired_offset"])


class SettingsTests(unittest.TestCase):
    def test_defaults_are_off(self):
        base = config()
        self.assertEqual(base["forecast_mode"], "off")
        self.assertEqual(base["expensive_floor"], 0.0)
        self.assertEqual((base["forecast_lead_hours"], base["forecast_gain"], base["forecast_max"]), (3.0, 0.25, 1.5))

    def test_validation(self):
        for bad in ({"forecast_mode": "maybe"}, {"forecast_lead_hours": 0.5}, {"forecast_lead_hours": 7},
                    {"forecast_gain": 2}, {"expensive_floor": 4}):
            with self.assertRaises(ControlError):
                cfg(**bad)
        config(forecast_mode="on")  # an empty weather entity means automatic, like the forecast chart
        with self.assertRaises(ControlError):
            config(expensive_floor=1.0)  # needs a price entity
        cfg(forecast_mode="shadow", expensive_floor=1.0)

    def test_old_settings_file_gets_the_new_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            saved = config()
            for key in ("forecast_mode", "forecast_lead_hours", "forecast_gain", "forecast_max", "expensive_floor"):
                saved.pop(key)
            import json
            (Path(folder) / "settings.json").write_text(json.dumps(saved))
            controller = Controller(Mock(), folder)
            self.assertEqual(controller.config["forecast_mode"], "off")
            self.assertEqual(controller.config["expensive_floor"], 0.0)

    def test_schedule_is_requested_and_forecast_passed_on(self):
        with tempfile.TemporaryDirectory() as folder:
            controller = Controller(Mock(), folder)
            controller.config = cfg(forecast_mode="shadow")
            provider = Mock(return_value={"windows": [], "prices": [], "forecast": falling(-4)})
            controller.preheat_provider = provider
            schedule = controller.preheat_schedule()
            provider.assert_called_once()
            self.assertEqual(controller.control_plan(NOW, schedule)["forecast"], falling(-4))

    def test_shadow_logs_once(self):
        with tempfile.TemporaryDirectory() as folder:
            controller = Controller(Mock(), folder)
            result = evaluate(cfg(forecast_mode="shadow"), house(), NOW, plan={"forecast": falling(-4)})
            messages = controller.shadow_step(result)
            self.assertTrue(any("prognos" in m.lower() for m in messages))
            controller.shadow_step(result)
            shadows = [e for e in controller.events.recent() if e["kind"] == "shadow"]
            self.assertEqual(len(shadows), 1)


if __name__ == "__main__":
    unittest.main()
