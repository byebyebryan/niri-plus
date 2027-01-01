"""Private power menu observations. No system bus or native services."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "components/desktop/lib"))
from bryan_linux_controls.controls import Unavailable
from bryan_linux_controls.fixture import FixturePower
from bryan_linux_controls.model import OperationRequest, ResultKind, TargetRef, Utility
from bryan_linux_controls.power import PowerBackend
from test_rofi_controls import initial_app, callback, selected_target, action_row, row_info, focused


class PowerContracts(unittest.TestCase):
    def setUp(self):
        self.peer = FixturePower()
        self.backend = PowerBackend(self.peer)
        self.now = 20
        self.peer.override.clock = lambda: self.now
        self.profile = TargetRef("power-profile", "platform")
        self.awake = TargetRef("idle-override", "awake")
        self.screen = TargetRef("idle-override", "screen")

    def request(self, ref, action_id):
        t, actions = self.backend.inspect_target(ref)
        a = next(a for a in actions if a.action_id == action_id)
        return OperationRequest("test", uuid.uuid4().hex, t.ref, action_id, t.revision, a.parameters)

    def test_profile_switch_only_advertised_and_not_held(self):
        cmd = self.request(self.profile, "profile-power-saver")
        self.assertFalse(self.peer.changes)
        self.assertEqual(self.backend.execute(cmd).kind, ResultKind.COMPLETE)
        self.assertEqual(self.backend.execute(cmd).kind, ResultKind.COMPLETE)
        self.assertEqual(self.backend.execute(replace(cmd, action_id="other")).kind, ResultKind.ERROR)
        self.assertEqual(self.peer.changes, ["power-saver"])
        cmd = self.request(self.profile, "profile-performance")
        self.peer.data["Profiles"].pop()
        self.assertEqual(self.backend.execute(cmd).kind, ResultKind.UNAVAILABLE)
        cmd = self.request(self.profile, "profile-balanced")
        self.peer.data["ActiveProfileHolds"] = [{"Profile": "power-saver"}]
        self.assertEqual(self.backend.execute(cmd).kind, ResultKind.UNAVAILABLE)
        self.assertEqual(self.peer.changes, ["power-saver"])

    def test_service_replacement_and_failed_readback(self):
        cmd = self.request(self.profile, "profile-performance")
        self.peer.owner = ":test.replaced"
        self.assertEqual(self.backend.execute(cmd).kind, ResultKind.UNAVAILABLE)
        self.assertFalse(self.peer.changes)
        self.peer.set_profile = lambda *args: None
        result = self.backend.execute(self.request(self.profile, "profile-performance"))
        self.assertEqual(result.kind, ResultKind.ERROR)
        self.assertIn("verify", result.message)

    def test_battery_optional_preserves_zero_and_omits_unknown_estimates(self):
        target = TargetRef("battery", "display-device")
        self.assertIn("4 h 32 min", self.backend.target(target).summary)
        self.peer.source.update(Percentage=0, TimeToEmpty=0)
        self.assertEqual(self.backend.target(target).status, "0%")
        self.assertNotIn("remaining", self.backend.target(target).summary)
        self.peer.source["IsPresent"] = False
        self.assertIsNone(self.backend.target(target))

    def test_battery_and_active_hold_precede_rows_that_only_mention_them(self):
        self.backend.execute(self.request(self.screen, "hold-900"))
        targets = self.backend.snapshot().targets
        refs = [target.ref for target in targets]
        self.assertLess(refs.index(TargetRef("battery", "display-device")),
                        refs.index(TargetRef("idle-policy", "current")))
        self.assertLess(refs.index(self.screen), refs.index(self.awake))
        self.assertEqual(targets[refs.index(self.awake)].status, "Included")

    def test_missing_services_are_independent(self):
        def missing():
            raise Unavailable("absent")
        self.peer.profiles = self.peer.battery = missing
        self.assertFalse(self.backend.actions(self.profile))
        self.assertTrue(self.backend.actions(self.awake))
        self.peer.policy = missing
        self.assertFalse(self.backend.actions(self.awake))
        self.assertTrue(self.backend.snapshot().targets)

    def test_duration_expiry_and_stale_cancel(self):
        cmd = self.request(self.awake, "hold-900")
        self.assertEqual(self.backend.execute(cmd).kind, ResultKind.COMPLETE)
        cancel = self.request(self.awake, "normal")
        self.now += 601
        self.assertIn("5 min left", self.backend.target(self.awake).summary)
        self.now += 299
        self.assertFalse(self.backend.target(self.awake).active)
        self.backend.execute(self.request(self.awake, "hold-900"))
        self.assertEqual(self.backend.execute(cancel).kind, ResultKind.UNAVAILABLE)
        self.assertTrue(self.backend.target(self.awake).active)
        self.assertEqual(self.backend.execute(self.request(self.awake, "normal")).kind, ResultKind.COMPLETE)
        self.assertFalse(self.backend.target(self.awake).active)

    def test_open_leaf_shortcuts_and_review_of_replacement(self):
        d, app, _ = initial_app(Utility.POWER, self.backend)
        self.addCleanup(d.cleanup)
        frame = callback(app, 1, selected_target(self.awake))
        self.assertIn("15 minutes", frame)
        self.assertEqual(focused(frame)["action"], "details")
        quick = callback(app, 16, action_row(frame, "hold-7200"))
        self.assertEqual(focused(quick)["action"], "back")
        review = callback(app, 1, action_row(quick, "hold-0"))
        self.assertEqual(focused(review)["decision"], "cancel")
        self.assertFalse(self.peer.changes)
        done = callback(app, 1, row_info(review)[1])
        self.assertEqual(self.peer.changes, [("awake", 0)])
        self.assertEqual(focused(done)["action"], "details")
        callback(app, 1, action_row(done, "back"))
        frame = callback(app, 1, selected_target(self.screen))
        review = callback(app, 1, action_row(frame, "hold-1800"))
        self.assertIn("Replaces", review)
        self.peer.allowed = False
        changed = callback(app, 1, row_info(review)[1])
        self.assertIn("State changed", changed)
        self.assertFalse(self.backend.actions(self.screen))
        self.assertEqual(self.peer.changes, [("awake", 0)])


class IdleOverrides(unittest.TestCase):
    """Exercise the real supervisor with fake children and an injected clock."""

    def setUp(self):
        from contextlib import redirect_stdout
        import io
        from unittest.mock import patch
        from test_desktop_power import power, POLICY, Child, CLOSED
        from bryan_linux_controls.idle import Overrides
        self.now = 10
        self.lid = "open"
        self.battery = True
        self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(patch.object(power, "lid_state", side_effect=lambda: self.lid))
        self.run = self.enterContext(patch.object(power.subprocess, "run", autospec=True))
        self.children = []

        def spawn(*args, **kwargs):
            child = Child(*args, **kwargs)
            self.children.append(child)
            return child
        self.policy = dict(POLICY, battery_lock_timeout=480, **{CLOSED: 600})
        self.state = power.LidIdle(self.policy, lambda: self.battery, spawn, Overrides(lambda: self.now))
        self.addCleanup(self.state.close)

    def change(self, mode, seconds):
        return self.state.control(self.state.control()["revision"], mode, seconds)

    def test_screen_preserves_lock_manual_sleep_and_rearms_on_expiry(self):
        status = self.state.control()
        self.assertEqual(status["suspend"], 1800)
        display, timer, monitor = self.state.display, self.state.timer, self.state.monitor
        self.assertIn("480", display.args)
        self.assertIn("before-sleep", display.args)
        self.change("screen", 900)
        self.assertIs(display, self.state.display)
        self.assertIsNone(self.state.timer)
        self.assertIsNone(self.state.monitor)
        self.assertTrue(timer.stdout.closed)
        self.assertEqual(monitor.poll(), 0)
        self.state.notify(timer, "suspend")
        self.now += 900
        self.state.refresh()
        self.assertIs(display, self.state.display)
        self.assertIsNotNone(self.state.timer)
        self.assertIsNotNone(self.state.monitor)
        self.assertEqual(self.state.control()["mode"], "normal")
        self.run.assert_not_called()

    def test_awake_keeps_display_timer_and_lid_close_clears_choice(self):
        self.state.refresh()
        monitor, timer = self.state.monitor, self.state.timer
        self.change("awake", 0)
        self.assertIs(self.state.monitor, monitor)
        self.assertIsNone(self.state.timer)
        self.lid = "closed"
        status = self.state.control()
        self.assertFalse(status["allowed"])
        self.assertEqual(status["mode"], "normal")
        self.assertEqual(self.state.timer.args[5], "600")
        self.state.notify(timer, "suspend")
        with self.assertRaises(ValueError):
            self.change("screen", 900)
        self.lid = "open"
        self.assertEqual(self.state.control()["mode"], "normal")
        self.assertEqual(self.state.timer.args[5], "1800")
        self.run.assert_not_called()

    def test_unknown_lid_and_prepare_sleep_end_both_kinds_of_hold(self):
        self.change("screen", 1800)
        self.lid = "unknown"
        self.assertFalse(self.state.control()["allowed"])
        self.assertIsNotNone(self.state.monitor)
        self.assertIsNotNone(self.state.timer)
        self.lid = "open"
        self.change("awake", 900)
        self.state.preparing = True
        self.assertEqual(self.state.control()["mode"], "normal")
        self.state.notify(self.state.timer, "suspend")
        self.run.assert_not_called()
        self.state.preparing = False
        self.assertEqual(self.state.control()["mode"], "normal")

    def test_reject_old_requests_and_unrecognized_durations(self):
        old = self.state.control()
        self.change("awake", 900)
        with self.assertRaises(ValueError):
            self.state.control(old["revision"], "normal", 0)
        for invalid in (("normal", 60), ("unknown", 900), ("screen", 7), ("screen", True)):
            with self.assertRaises(ValueError):
                self.change(*invalid)
        self.assertEqual(self.state.control()["mode"], "awake")

    def test_ordinary_policy_without_lid_timer_rearms_only_current_source(self):
        self.policy.pop("battery_lid_closed_suspend_timeout")
        self.change("awake", 900)
        self.battery = False
        self.assertEqual(self.state.control()["source"], "ac")
        self.assertIsNone(self.state.timer)
        self.change("normal", 0)
        self.assertIsNone(self.state.timer)
        self.battery = True
        self.assertEqual(self.state.control()["suspend"], 1800)
        self.assertIsNotNone(self.state.timer)
        self.assertNotIn("1800", self.state.display.args)

    def test_reject_request_after_power_change_even_if_mode_is_unchanged(self):
        revision = self.state.control()["revision"]
        self.battery = False
        with self.assertRaises(ValueError):
            self.state.control(revision, "awake", 900)
        self.assertEqual(self.state.control()["mode"], "normal")

    def test_no_timed_lock_does_not_add_a_third_listener(self):
        self.policy["battery_lock_timeout"] = 0
        self.state.refresh()
        self.assertIsNone(self.state.monitor)
        self.assertIn("600", self.state.display.args)
        self.assertIsNotNone(self.state.timer)
        self.change("screen", 900)
        self.assertNotIn("600", self.state.display.args)
        self.assertIn("before-sleep", self.state.display.args)
        self.assertIn("after-resume", self.state.display.args)
        self.assertIsNone(self.state.timer)

    def test_sleep_keeps_the_exact_before_sleep_child_until_resume(self):
        self.policy.update(battery_lock_timeout=0, lock_before_suspend=True)
        self.state.refresh()
        locker = self.state.display
        self.assertIn("desktop-lock.service", locker.args[locker.args.index("before-sleep") + 1])
        self.change("screen", 900)
        self.assertIs(self.state.display, locker)
        self.state.preparing = True
        self.state.refresh("sleep")
        self.assertIsNone(self.state.timer)
        self.assertIsNone(self.state.monitor)
        self.assertEqual(self.state.control()["mode"], "normal")
        self.assertIs(self.state.display, locker)
        self.assertIsNone(locker.poll())
        self.state.preparing = False
        self.state.refresh("resume")
        self.assertIsNotNone(self.state.timer)
        self.assertIsNotNone(self.state.monitor)
        self.assertIs(self.state.display, locker)

    def test_recovery_after_a_failed_timer_spawn(self):
        from unittest.mock import patch
        self.change("awake", 900)
        with patch.object(self.state, "spawn", side_effect=OSError("failed")):
            with self.assertRaises(OSError):
                self.change("normal", 0)
        self.state.refresh()
        self.assertIsNotNone(self.state.timer)
        self.assertEqual(self.state.control()["mode"], "normal")


if __name__ == "__main__":
    unittest.main()
