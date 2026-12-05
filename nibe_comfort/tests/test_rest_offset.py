import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from controller import ControlError, Controller, rest_offset
from test_controller import config, entity, fixtures


class RestOffsetValueTests(unittest.TestCase):
    def test_base_plus_correction_on_step_grid(self):
        cfg = config(base_offset=-1, auto_base_enabled=True)
        self.assertEqual(rest_offset(cfg, 0.4, -10, 10, 1), -1)
        self.assertEqual(rest_offset(cfg, 0.6, -10, 10, 1), 0)

    def test_correction_ignored_when_auto_base_off(self):
        self.assertEqual(rest_offset(config(base_offset=-1), 1.8, -10, 10, 1), -1)

    def test_clamped_to_safety_limits_and_entity_range(self):
        self.assertEqual(rest_offset(config(base_offset=2, max_offset=2, auto_base_enabled=True), 1.5, -10, 10, 1), 2)
        self.assertEqual(rest_offset(config(base_offset=-3, min_offset=-3), 0, -2, 10, 1), -2)

    def test_no_value_inside_limits_raises(self):
        with self.assertRaises(ControlError):
            rest_offset(config(min_offset=0.2, max_offset=0.8), 0, -10, 10, 1)


class RestoreBaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.offset = -3
        self.ha = Mock()
        self.ha.states.side_effect = lambda: [e for e in fixtures() if e["entity_id"] != "number.offset"] + [
            entity("number.offset", self.offset, min=-10, max=10, step=1)]
        self.ha.integration_registry.return_value = []
        self.controller = Controller(self.ha, self.temp.name)

    def kinds(self):
        return [event["kind"] for event in self.controller.events.recent()]

    def test_off_by_default_leaves_offset(self):
        self.controller.config = config(enabled=True, base_offset=-1)
        self.assertIsNone(self.controller.restore_base_offset("test"))
        self.ha.set_offset.assert_not_called()

    def test_stop_writes_base_offset(self):
        self.controller.config = config(enabled=True, base_offset=-1, restore_base_on_stop=True)
        self.assertIsNone(self.controller.restore_base_offset("tillägget stoppas", timeout=5))
        self.ha.set_offset.assert_called_once_with("number.offset", -1, timeout=5)
        self.assertIn("rest_offset_sent", self.kinds())

    def test_already_on_base_no_write(self):
        self.offset = -1
        self.controller.config = config(enabled=True, base_offset=-1, restore_base_on_stop=True)
        self.controller.restore_base_offset("test")
        self.ha.set_offset.assert_not_called()
        self.assertIn("rest_offset_kept", self.kinds())

    def test_monitoring_only_never_writes(self):
        self.controller.config = config(enabled=False, base_offset=-1, restore_base_on_stop=True)
        self.controller.restore_base_offset("test")
        self.ha.set_offset.assert_not_called()

    def test_vacation_and_test_are_left_alone(self):
        self.controller.config = config(enabled=True, base_offset=-1, restore_base_on_stop=True)
        self.controller.vacation = {"phase": "active"}
        self.controller.restore_base_offset("test")
        self.controller.vacation = None
        self.controller.test = {"phase": "running"}
        self.controller.restore_base_offset("test")
        self.ha.set_offset.assert_not_called()

    def test_failed_write_reported_not_raised(self):
        self.controller.config = config(enabled=True, base_offset=-1, restore_base_on_stop=True)
        self.ha.set_offset.side_effect = ControlError("timeout")
        self.assertIn("timeout", self.controller.restore_base_offset("test"))
        self.assertIn("rest_offset_failed", self.kinds())

    def test_switching_control_off_writes_base(self):
        self.controller.config = config(enabled=True, base_offset=-1, restore_base_on_stop=True)
        self.controller.save(config(enabled=False, base_offset=-1, restore_base_on_stop=True))
        self.ha.set_offset.assert_called_once()
        self.assertEqual(self.ha.set_offset.call_args.args, ("number.offset", -1))

    def test_switching_control_off_without_option_leaves_offset(self):
        self.controller.config = config(enabled=True, base_offset=-1)
        self.controller.save(config(enabled=False, base_offset=-1))
        self.ha.set_offset.assert_not_called()

    def test_saving_while_enabled_does_not_restore(self):
        self.controller.config = config(enabled=True, base_offset=-1, restore_base_on_stop=True)
        self.controller.save(config(enabled=True, base_offset=-1, restore_base_on_stop=True, target_temperature=22))
        self.ha.set_offset.assert_not_called()


if __name__ == "__main__":
    unittest.main()
