"""Desktop idle tests. No live seat, bus, lid or suspend calls."""
from contextlib import redirect_stdout
import importlib.machinery
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
loader = importlib.machinery.SourceFileLoader("desktop_power", str(ROOT / "components/desktop/bin/desktop-power"))
power = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(power)
EXAMPLE = (ROOT / "examples/session/power.toml.example").read_text()
POLICY = tomllib.loads(EXAMPLE)
CLOSED = power.CLOSED_TIMEOUT


class Child:
    def __init__(self, args, **kwargs):
        self.args = args
        self.stdout = io.BytesIO() if "stdout" in kwargs else None
        self.returncode = None

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = 0

    def wait(self, timeout):
        assert self.returncode == 0


class LidPolicy(unittest.TestCase):
    def setUp(self):
        self.battery = True
        self.lid = "open"
        self.now = 0
        self.children = []
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(patch.object(power, "lid_state", side_effect=lambda: self.lid))
        self.enterContext(patch.object(power.time, "monotonic", side_effect=lambda: self.now))
        self.run = self.enterContext(patch.object(power.subprocess, "run", autospec=True))
        self.state = power.LidIdle(dict(POLICY, **{CLOSED: 600}), lambda: self.battery, self.spawn)
        self.addCleanup(self.state.close)

    def spawn(self, args, **kwargs):
        child = Child(args, **kwargs)
        alive = [c for c in self.children if c.poll() is None]
        self.assertFalse(any(bool(c.stdout) == bool(child.stdout) for c in alive))
        self.children.append(child)
        return child

    def check(self, seconds):
        self.state.refresh()
        child = self.state.timer
        if seconds:
            self.assertIsNotNone(child)
            self.assertEqual(child.args[4:7], ["timeout", str(seconds), "echo suspend"])
            self.assertNotIn(power.DISPLAY_ON, child.args)
            self.assertNotIn(power.LOCK, child.args)
        else:
            self.assertIsNone(child)
        return child

    def test_legacy_is_unchanged_and_lid_feature_is_explicit(self):
        battery = power.idle_command(POLICY, True, "/test helper")
        self.assertIn("'/test helper' suspend-battery", battery)
        self.assertNotIn("1800", power.idle_command(POLICY, False))
        self.check(1800)
        display = self.state.display.args
        self.assertNotIn("1800", display)
        self.assertEqual(display.count("timeout"), 1)
        self.assertIn("600", display)
        self.assertEqual(display[-2:], ["lock", power.LOCK])
        power.maybe_suspend(self.state.policy, True, power=lambda: True, run=self.run)
        self.run.assert_not_called()

    def test_lid_changes_replace_only_suspend_and_reject_stale_events(self):
        first = self.check(1800)
        display = self.state.display
        self.now += 1500
        self.lid = "closed"
        second = self.check(600)
        self.assertTrue(first.stdout.closed)
        self.assertIs(second, self.check(600))
        self.now += 540
        self.lid = "open"
        third = self.check(1800)
        self.assertIs(self.state.display, display)
        self.assertIsNot(first, third)
        self.assertTrue(second.stdout.closed)
        self.state.notify(second, "suspend")
        self.state.notify(first, "suspend")
        self.run.assert_not_called()

    def test_power_and_lid_sequence(self):
        self.battery = False
        self.check(0)
        self.lid = "closed"
        self.check(0)
        self.battery = True
        old = self.check(600)
        self.battery = False
        self.check(0)
        self.state.notify(old, "suspend")
        self.lid = "open"
        self.battery = True
        self.check(1800)
        self.assertEqual(sum(c.stdout is None for c in self.children), 1)
        self.run.assert_not_called()

    def test_source_specific_display_and_explicit_ac_timeout(self):
        self.state.policy.update(ac_monitor_timeout=800, ac_suspend_timeout=2000)
        self.check(1800)
        self.lid = "closed"
        self.battery = False
        self.check(2000)
        self.assertIn("800", self.state.display.args)
        self.assertNotIn("600", self.state.display.args)

    def test_closed_zero_disables_only_closed_suspend(self):
        self.state.policy[CLOSED] = 0
        self.lid = "closed"
        self.check(0)
        self.lid = "open"
        self.check(1800)

    def test_rapid_transition_and_sleep_resume_rearm(self):
        self.lid = "closed"
        first = self.check(600)
        self.state.refresh("lid")
        self.assertTrue(first.stdout.closed)
        second = self.check(600)
        self.state.notify(second, "sleeping")
        self.state.notify(second, "suspend")
        self.run.assert_not_called()
        self.state.notify(second, "resumed")
        self.assertIsNot(second, self.check(600))
        self.assertIn("reason=resume", self.output.getvalue())

    def test_final_lid_and_ac_recheck(self):
        self.lid = "closed"
        first = self.check(600)
        self.lid = "open"
        self.state.notify(first, "suspend")
        second = self.check(1800)
        self.battery = False
        self.state.notify(second, "suspend")
        self.check(0)
        self.run.assert_not_called()
        self.assertEqual(self.output.getvalue().count("event=skipped"), 2)

    def test_expiry_dispatch_and_resume_on_changed_power(self):
        self.lid = "closed"
        timer = self.check(600)
        self.state.notify(timer, "suspend")
        self.run.assert_called_once()
        self.assertEqual(self.run.call_args.args[0], ["systemctl", "--no-ask-password", "suspend"])
        self.assertIn("event=suspend-queued", self.output.getvalue())
        self.state.notify(timer, "sleeping")
        self.battery = False
        self.state.notify(timer, "resumed")
        self.check(0)

    def test_sleep_never_confirmed_requires_a_fresh_interval(self):
        self.lid = "closed"
        timer = self.check(600)
        self.state.notify(timer, "suspend")
        self.now += 59
        self.assertIs(timer, self.check(600))
        self.state.notify(timer, "suspend")
        self.now += 1
        self.assertIsNot(timer, self.check(600))
        self.state.notify(timer, "suspend")
        self.run.assert_called_once()
        self.assertIn("event=sleep-unconfirmed", self.output.getvalue())

    def test_logind_diagnostics_filter_and_deduplicate(self):
        self.check(1800)
        self.state.inhibitors_changed("handle-power-key")
        self.lid = "closed"
        timer = self.check(600)
        self.state.notify(timer, "quiet")
        for value in ("handle-power-key:idle", "idle", "idle:sleep", "shutdown"):
            self.state.inhibitors_changed(value)
        self.assertFalse(self.state.quiet)
        output = self.output.getvalue()
        self.assertEqual(output.count("event=logind-inhibition"), 3)
        self.assertIn("blocked=idle+sleep", output)
        self.assertIn("blocked=none", output)
        self.assertNotIn("handle-power-key", output)
        self.assertIs(timer, self.state.timer)

    def test_unknown_lid_uses_open_timeout(self):
        self.lid = "closed"
        timer = self.check(600)
        self.lid = "unknown"
        self.state.notify(timer, "suspend")
        self.check(1800)
        self.run.assert_not_called()

    def test_failure_rearms_after_a_fresh_idle_interval(self):
        self.lid = "closed"
        timer = self.check(600)
        self.run.side_effect = subprocess.CalledProcessError(1, "private error")
        self.state.notify(timer, "suspend")
        self.assertIsNot(timer, self.check(600))
        output = self.output.getvalue()
        self.assertIn("event=suspend-failed", output)
        self.assertIn("logind_blockers=unavailable", output)
        self.assertNotIn("private error", output)

    def test_limited_diagnostics_only_when_closed_and_lingering(self):
        self.check(1800)
        self.now += 3600
        self.check(1800)
        self.lid = "closed"
        timer = self.check(600)
        self.state.notify(timer, "quiet")
        self.state.notify(timer, "interrupted")
        self.now += 629
        self.check(600)
        self.run.assert_not_called()
        self.run.return_value.stdout = json.dumps([
            dict(what="shutdown:sleep", mode="block", comm="backup", why="private info"),
            dict(what="idle", mode="block", comm="some\napp", who="Private title"),
            dict(what="sleep", mode="delay", comm="swayidle"),
            dict(what="handle-power-key", mode="block", comm="niri"),
        ])
        self.now += 1
        self.check(600)
        self.now += 899
        self.check(600)
        self.assertEqual(self.run.call_count, 1)
        self.now += 1
        self.check(600)
        self.assertEqual(self.run.call_count, 2)
        output = self.output.getvalue()
        self.assertIn("event=idle-interrupted", output)
        self.assertIn("logind_blockers=backup/sleep,some_app/idle", output)
        self.assertNotRegex(output, "(?i)private|swayidle|niri")
        self.assertIs(timer, self.state.timer)

    def test_child_failure_and_cleanup(self):
        child = self.check(1800)
        child.returncode = 1
        with self.assertRaisesRegex(RuntimeError, "swayidle"):
            self.state.refresh()
        self.state.close()
        self.assertTrue(child.stdout.closed)
        self.assertTrue(all(c.poll() is not None for c in self.children))


class SensorAndConfig(unittest.TestCase):
    def test_acpi_sensor(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(power.lid_state(root), "unknown")
            file = root / "LID/state"
            file.parent.mkdir()
            for value, expected in (("open", "open"), ("closed", "closed"), ("ajar", "unknown")):
                file.write_text(f"state:        {value}\n")
                self.assertEqual(power.lid_state(root), expected)
            file.write_text("error: closed")
            self.assertEqual(power.lid_state(root), "unknown")
            file.write_text("state: closed")
            (root / "LID2").mkdir()
            (root / "LID2/state").write_text("state: open")
            self.assertEqual(power.lid_state(root), "unknown")

    def test_validate_closed_timeout(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(power.os.environ, XDG_CONFIG_HOME=directory):
            file = Path(directory) / "desktop-session/power.toml"
            file.parent.mkdir()
            for value in ("true", "-1", '"600"', "10.1", "2147484"):
                file.write_text(EXAMPLE + f"\n{CLOSED} = {value}\n")
                with self.assertRaises(ValueError):
                    power.load_policy()
            file.write_text(EXAMPLE + f"\n{CLOSED} = 600\n")
            self.assertEqual(power.load_policy()[CLOSED], 600)


if __name__ == "__main__":
    unittest.main()
