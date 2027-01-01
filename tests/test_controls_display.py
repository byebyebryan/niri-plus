"""Inert display controls, fake sysfs and isolated display trial contracts."""

from dataclasses import replace
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "components/desktop/lib"))
from bryan_linux_controls import layout
from bryan_linux_controls.controls import Unavailable
from bryan_linux_controls.display import DisplayBackend, Lights
from bryan_linux_controls.fixture import FixtureDisplay
from bryan_linux_controls.layout import Layout, LayoutError
from bryan_linux_controls.model import OperationRequest, ResultKind, Utility
from test_rofi_controls import callback, initial_app, selected_target, action_row, focused


class DisplayContracts(unittest.TestCase):
    def setUp(self):
        self.peer = FixtureDisplay()
        self.now = 20
        self.peer.clock = lambda: self.now
        self.backend = DisplayBackend(self.peer.layout, self.peer.preview, self.peer)
        self.addCleanup(self.backend.close)
        self.panel, self.profile, self.monitor = (t.ref for t in self.backend.snapshot().targets)

    def request(self, ref, prefix):
        target, actions = self.backend.inspect_target(ref)
        action = next(a for a in actions if a.action_id.startswith(prefix))
        return OperationRequest("test", uuid.uuid4().hex, ref, action.action_id, target.revision, action.parameters)

    def open_target(self, ref):
        directory, app, _ = initial_app(Utility.DISPLAY, self.backend)
        self.addCleanup(directory.cleanup)
        return app, callback(app, 1, selected_target(ref))

    def test_brightness_repeats_and_old_rows_cannot_replay(self):
        app, frame = self.open_target(self.panel)
        self.assertEqual(focused(frame)["action"], "details")
        plus = action_row(frame, "brightness-up")
        done = callback(app, 1, plus)
        self.assertIn("50%", done)
        self.assertEqual(focused(done)["action"], "brightness-up")
        self.assertIn("no longer matches", callback(app, 1, plus))
        self.assertEqual(self.peer.brightness, 50)
        callback(app, 1, focused(done))
        self.assertEqual(self.peer.brightness, 55)
        self.peer.brightness = 1
        self.backend.execute(self.request(self.panel, "brightness-down"))
        self.assertEqual(self.peer.brightness, 1)

    def test_position_arguments_accept_negative_coordinates(self):
        with patch.object(layout, "_command") as run:
            layout._set("position", "eDP-1", (-120, 80))
            run.assert_called_once_with("niri", "msg", "output", "eDP-1", "position", "set", "--", "-120", "80")

    def test_profile_defaults_to_revert_then_accepts_explicit_keep(self):
        app, frame = self.open_target(self.profile)
        cmd = self.request(self.profile, "profile-")
        pending = callback(app, 1, action_row(frame, cmd.action_id))
        self.assertEqual(self.peer.profile, "Reading")
        self.assertEqual(focused(pending)["action"], "revert-display")
        self.assertIn("15 s", pending)
        old_keep = action_row(pending, "keep-display")
        done = callback(app, 1, focused(pending))
        self.assertEqual(self.peer.profile, "Desk")
        self.assertEqual(focused(done)["action"], "details")
        pending = callback(app, 1, action_row(done, cmd.action_id))
        self.assertIn("no longer matches", callback(app, 1, old_keep))
        done = callback(app, 1, action_row(pending, "keep-display"))
        self.assertIn("kept", done)
        self.assertEqual(self.peer.profile, "Reading")

    def test_poll_counts_down_and_expired_keep_cannot_win(self):
        cmd = self.request(self.monitor, "scale-")
        app, frame = self.open_target(self.monitor)
        pending = callback(app, 1, action_row(frame, cmd.action_id))
        self.now += 13
        self.assertIn("2 s", callback(app, 28))
        self.now += 2
        done = callback(app, 1, action_row(pending, "keep-display"))
        self.assertIn("restored", done)
        self.assertEqual(self.peer.scale, 1.25)

    def test_timeout_or_close_restores_previous_mode(self):
        for outcome in ("close", "timeout"):
            cmd = self.request(self.monitor, "mode-")
            result = self.backend.execute(cmd)
            self.assertEqual(result.kind, ResultKind.PENDING)
            self.assertEqual(self.peer.mode, 1)
            self.assertEqual(self.backend.execute(cmd), result)
            if outcome == "close":
                self.backend.close()
            else:
                self.now += 15
                self.assertIn("restored", self.backend.refresh(result.pending).message)
            self.assertEqual(self.peer.mode, 0)
            self.assertEqual(self.backend.finish_preview(result.pending, True).kind, ResultKind.ERROR)

    def test_stale_monitor_and_forged_values_never_apply(self):
        cmd = self.request(self.monitor, "scale-")
        forged = replace(cmd, request_id="different", parameters=dict(cmd.parameters, value="9"))
        self.assertEqual(self.backend.execute(forged).kind, ResultKind.UNAVAILABLE)
        self.peer.serial = "replacement"
        self.assertEqual(self.backend.execute(cmd).kind, ResultKind.UNAVAILABLE)
        self.assertFalse(self.peer.changes)

    def test_missing_niri_leaves_panel_usable(self):
        self.backend.read_layout = Mock(side_effect=LayoutError("No display session."))
        self.assertIn("Backlight", self.backend.snapshot().notice)
        self.assertEqual(self.backend.execute(self.request(self.panel, "brightness-up")).kind, ResultKind.COMPLETE)


class Backlights(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.runner = Mock()
        self.lights = Lights(self.root, self.runner)
        self.enterContext(patch("bryan_linux_controls.display.shutil.which", return_value="/bin/ddcutil"))

    def connector(self, name="card0-DP-1"):
        path = self.root / "drm" / name
        path.mkdir(parents=True)
        (self.root / "i2c-4").mkdir(exist_ok=True)
        (path / "ddc").symlink_to(self.root / "i2c-4")
        (path / "edid").write_bytes(b"A" * 128)
        (path / "status").write_text("connected")
        return path

    def test_only_panel_class_one_device_and_nonzero_minimum(self):
        path = self.root / "backlight/intel_backlight"
        path.mkdir(parents=True)
        (path / "brightness").write_text("2")
        (path / "max_brightness").write_text("1000")
        (self.root / "leds/kbd_backlight").mkdir(parents=True)
        (light, values), = self.lights.panels()
        self.assertEqual(values, (2, 1000))
        self.runner.assert_not_called()
        def write(cmd, **kwargs):
            self.assertEqual(cmd, ("brightnessctl", "--class=backlight", "--device=intel_backlight", "set", "1"))
            (path / "brightness").write_text(cmd[-1])
            return subprocess.CompletedProcess(cmd, 0, b"")
        self.runner.side_effect = write
        self.lights.adjust(light, -1)
        self.assertEqual((path / "brightness").read_text(), "1")

    def test_ddc_is_opt_in_bound_and_read_back(self):
        self.connector()
        light = self.lights.external("DP-1")
        self.assertIsNotNone(light)
        self.runner.assert_not_called()
        self.runner.side_effect = [subprocess.CompletedProcess([], 0, out) for out in
                                   (b"VCP 10 C 45 100", b"", b"VCP 10 C 50 100")]
        self.assertEqual(self.lights.adjust(light, 1), 50)
        commands = [c.args[0] for c in self.runner.call_args_list]
        self.assertEqual(commands[1], ("ddcutil", "--bus", "4", "setvcp", "10", "50"))
        self.assertEqual(commands[0], commands[-1])
        self.assertEqual(commands[0][-2:], ("getvcp", "10"))

    def test_replaced_monitor_between_read_and_write_blocks_adjustment(self):
        path = self.connector()
        light = self.lights.external("DP-1")
        def get(cmd, **kwargs):
            (path / "edid").write_bytes(b"B" * 128)
            return subprocess.CompletedProcess(cmd, 0, b"VCP 10 C 40 100")
        self.runner.side_effect = get
        with self.assertRaises(Unavailable):
            self.lights.adjust(light, 1)
        self.assertEqual(self.runner.call_count, 1)
        self.assertIn("getvcp", self.runner.call_args.args[0])

    def test_missing_ambiguous_and_invalid_monitor_cannot_write(self):
        path = self.connector()
        light = self.lights.external("DP-1")
        for value in (b"VCP 10 C 0 0", b"VCP 10 C 110 100", b"unsupported"):
            self.runner.return_value = subprocess.CompletedProcess([], 0, value)
            with self.assertRaises(Unavailable):
                self.lights.adjust(light, 1)
        (path / "status").write_text("disconnected")
        self.assertIsNone(self.lights.external("DP-1"))
        (path / "status").write_text("connected")
        self.connector("card1-DP-1")
        self.assertIsNone(self.lights.external("DP-1"))
        self.assertIsNone(self.lights.external("../DP-1"))
        self.assertFalse(any("setvcp" in call.args[0] for call in self.runner.call_args_list))

    def test_connectors_sharing_one_bus_are_not_independently_addressable(self):
        self.connector()
        self.connector("card0-DP-2")
        self.assertIsNone(self.lights.external("DP-1"))
        self.assertIsNone(self.lights.external("DP-2"))
        self.runner.assert_not_called()

    def test_panel_without_brightnessctl_still_reports_brightness(self):
        path = self.root / "backlight/panel"
        path.mkdir(parents=True)
        (path / "brightness").write_text("10")
        (path / "max_brightness").write_text("40")
        with patch("bryan_linux_controls.display.shutil.which", return_value=None):
            backend = DisplayBackend(read=Mock(side_effect=LayoutError("Missing Niri")), lights=self.lights)
            panel, = backend.snapshot().targets
            self.assertEqual(panel.status, "25%")
            self.assertFalse(any(action.enabled for action in backend.actions(panel.ref)))
        self.runner.assert_not_called()


class LayoutContracts(unittest.TestCase):
    def setUp(self):
        self.peer = FixtureDisplay()
        self.before = self.peer.layout()
        self.read = self.enterContext(patch.object(Layout, "read", side_effect=self.peer.layout))
        def change(kind, name, value):
            self.assertEqual((kind, name), ("scale", "eDP-1"))
            self.peer.scale = float(value)
        self.change = self.enterContext(patch.object(layout, "_set", side_effect=change))

    def trial(self, ask=lambda _: False, value="1.5"):
        return layout.trial(self.before.revision, "scale", "eDP-1", value, ask)

    def test_no_invalid_or_same_value_writes(self):
        for value in ("--bad", "1.25", "5", "1.2"):
            with self.assertRaises(LayoutError):
                self.trial(value=value)
        self.peer.serial = "new"
        with self.assertRaises(LayoutError):
            self.trial()
        self.change.assert_not_called()

    def test_revert_keep_and_loss_of_editor(self):
        self.assertEqual(self.trial(), "reverted")
        self.assertEqual(self.peer.scale, 1.25)
        with self.assertRaises(BrokenPipeError):
            self.trial(Mock(side_effect=BrokenPipeError))
        self.assertEqual(self.peer.scale, 1.25)
        self.assertEqual(self.trial(lambda _: True), "kept")
        self.assertEqual(self.peer.scale, 1.5)

    def test_no_rollback_over_hotplug_or_external_change(self):
        for change in ("serial", "scale"):
            def editor(_):
                setattr(self.peer, change, "new" if change == "serial" else 2)
                return False
            with self.assertRaisesRegex(LayoutError, "externally"):
                self.trial(editor)
            self.assertEqual(self.change.call_count, 1)
            self.change.reset_mock()
            self.peer.serial = "fixture-monitor"
            self.peer.scale = 1.25

    def test_partial_command_failure_only_reverts_the_requested_setting(self):
        for observed, count in ((1.5, 2), (2, 1)):
            with self.subTest(observed=observed):
                def set_scale(kind, name, value):
                    if value == "1.5":
                        self.peer.scale = observed
                        raise LayoutError("Command timed out")
                    self.peer.scale = float(value)
                self.change.reset_mock()
                self.change.side_effect = set_scale
                self.peer.scale = 1.25
                with self.assertRaises(LayoutError):
                    self.trial()
                self.assertEqual(self.change.call_count, count)
                self.assertEqual(self.peer.scale, 1.25 if observed == 1.5 else 2)

    def test_reverting_a_profile_restores_position_after_mode_transform_and_scale(self):
        self.peer.scale = 1.75
        self.peer.mode = 1
        self.peer.position = (-120, 80)
        self.peer.transform = "Flipped90"
        manually_adjusted = self.peer.layout()
        def switch(kind, name, value):
            if kind == "profile":
                self.peer.profile = value
                self.peer.scale = 1.5 if value == "Reading" else 1.25
                self.peer.mode = 0
                self.peer.position = (0, 0)
                self.peer.transform = "Normal"
            elif kind == "mode":
                self.peer.mode = self.peer.layout().options(kind, name).index(value)
            elif kind == "transform":
                self.assertEqual(value, "flipped-90")
                self.peer.transform = "Flipped90"
            elif kind == "scale":
                self.peer.scale = float(value)
            else:
                self.assertEqual(kind, "position")
                self.peer.position = value
        self.change.side_effect = switch
        result = layout.trial(manually_adjusted.revision, "profile", "kanshi", "Reading", lambda _: False)
        self.assertEqual(result, "reverted")
        self.assertEqual(self.peer.layout().revision, manually_adjusted.revision)
        self.assertEqual([c.args[0] for c in self.change.call_args_list],
                         ["profile", "profile", "mode", "transform", "scale", "position"])

    def test_profile_does_not_overwrite_external_position_or_start_with_invalid_restore_data(self):
        def switch(kind, name, value):
            self.peer.profile = value
            self.peer.position = (0, 0)

        def moved(_):
            self.peer.position = (180, 30)
            return False

        self.change.side_effect = switch
        self.peer.position = (120, 80)
        with self.assertRaisesRegex(LayoutError, "externally"):
            layout.trial(self.peer.layout().revision, "profile", "kanshi", "Reading", moved)
        self.change.assert_called_once_with("profile", "kanshi", "Reading")
        self.assertEqual(self.peer.position, (180, 30))
        self.change.reset_mock()
        for key, value in (("x", None), ("y", False), ("x", 2**31), ("transform", "unknown")):
            current = self.peer.layout()
            current.outputs["eDP-1"]["logical"][key] = value
            invalid = Layout("test", current.outputs, current.profiles)
            self.assertFalse(invalid.options("profile", "kanshi"))
            self.assertTrue(invalid.options("scale", "eDP-1"))
            with patch.object(Layout, "read", return_value=invalid), self.assertRaises(LayoutError):
                layout.trial(invalid.revision, "profile", "kanshi", "Desk", moved)
        self.change.assert_not_called()

    def test_an_independent_move_during_restore_aborts_before_setting_position(self):
        self.peer.position = (120, 80)
        before = self.peer.layout()
        self.peer.position = (0, 0)
        after = self.peer.layout()
        self.peer.position = (180, 30)
        with self.assertRaisesRegex(LayoutError, "changed while restoring"):
            layout._restore_adjustments(before, after)
        self.change.assert_not_called()

    def test_only_simple_named_kanshi_profiles_are_advertised(self):
        base = '# test\nprofile "Desk" {\n output DP-1 enable\n}\nprofile Travel {\n}\n'
        self.assertEqual(layout._profile_names(base), ("Desk", "Travel"))
        for extra in ('include "other.conf"', "exec echo test", "profile Desk {", "profile other { exec date }"):
            self.assertFalse(layout._profile_names(base + extra))

    def test_custom_disabled_and_invalid_outputs(self):
        outputs = self.before.outputs
        outputs["eDP-1"]["is_custom_mode"] = True
        self.assertFalse(Layout("x", outputs).options("mode", "eDP-1"))
        self.assertFalse(Layout("x", outputs, self.before.profiles).options("profile", "kanshi"))
        safe = dict(self.before.profiles, changes_mode=False)
        self.assertTrue(Layout("x", outputs, safe).options("profile", "kanshi"))
        outputs["eDP-1"]["current_mode"] = None
        self.assertFalse(Layout("x", outputs).options("scale", "eDP-1"))
        outputs["eDP-1"]["current_mode"] = -1
        with self.assertRaises(LayoutError):
            Layout("x", outputs)
        self.assertTrue(layout._matches("scale", "1.498", "1.5"))


if __name__ == "__main__":
    unittest.main()
