"""System is a directory into the direct pickers, never an action interpreter."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "components/desktop/lib"))
from niri_plus_controls import runtime, system
from niri_plus_controls.controls import Unavailable
from niri_plus_controls.model import TargetRef, Utility
from test_rofi_controls import callback, initial_app, selected_target, row_info


class DirectoryContracts(unittest.TestCase):
    def open_directory(self):
        backend = runtime._make_backend(Utility.SYSTEM, fixture=True)
        directory, app, _ = initial_app(Utility.SYSTEM, backend)
        self.addCleanup(directory.cleanup)
        return app, backend

    def test_only_explicit_listed_entries_open(self):
        for name in system.ENTRIES:
            with self.subTest(control=name):
                app, backend = self.open_directory()
                ref = TargetRef("control", name)
                for bad in (TargetRef("other", name), TargetRef("control", "system"),
                            TargetRef("control", "audio --flag"), TargetRef("control", "shutdown")):
                    self.assertIsNotNone(callback(app, 1, selected_target(bad)))
                    self.assertIsNone(app.launch_control)
                self.assertIsNotNone(callback(app, 2, selected_target(ref)))
                self.assertIsNone(app.launch_control)
                self.assertIsNone(callback(app, 1, selected_target(ref)))
                self.assertEqual(app.launch_control, name)

    def test_search_metadata_details_back_and_refresh_are_passive(self):
        with patch.object(system, "Status", side_effect=AssertionError), \
                patch.object(system, "external_command", side_effect=AssertionError):
            app, _ = self.open_directory()
            entry = selected_target(TargetRef("control", "power"))
            frame = callback(app, 10, entry)
            self.assertIn("caffeine", frame)
            self.assertIn("microphones", frame)
            self.assertIn("Balanced", frame)
            self.assertNotIn("Balanced · 76%", frame)
            callback(app, 16, entry)
            details = callback(app, 1, entry)
            self.assertIn("Status", details)
            callback(app, 1, row_info(details)[-1])
            self.assertIsNone(app.launch_control)

    def test_missing_optional_command_keeps_directory_open(self):
        with patch.object(system, "Status", return_value=lambda key: ""), \
                patch.object(system, "external_command", return_value=None):
            directory, app, _ = initial_app(Utility.SYSTEM, system.SystemBackend())
            self.addCleanup(directory.cleanup)
            row = selected_target(TargetRef("control", "notifications"))
            self.assertIn("Requires swaync-client", callback(app, 1, row))
            self.assertIsNone(app.launch_control)

    def test_no_shell_or_mutating_commands(self):
        with patch.object(system.shutil, "which", return_value="/bin/swaync-client"):
            self.assertEqual(system.external_command("notifications"),
                             ["/bin/swaync-client", "--skip-wait", "--open-panel"])
        self.assertEqual(Path(system.external_command("session")[0]).name, "desktop-session-menu")
        for entry in (*system.PICKERS, "reboot", "system", "../../bin/sh"):
            self.assertIsNone(system.external_command(entry))

    def test_summary_reads_are_independent_and_never_launch_a_picker(self):
        with patch.object(system, "PowerBus") as power, patch.object(system, "_read") as command:
            hints = system.Status()
            bus = power.return_value
            bus._call.side_effect = [("/active/1",), ("Home Wi-Fi",),
                                     ({"/a": {"org.bluez.Adapter1": {"Powered": True}},
                                       "/d": {"org.bluez.Device1": {"Connected": True}}},), (True,)]
            self.assertEqual(hints("network"), "Home Wi-Fi")
            self.assertEqual(hints("bluetooth"), "1 connected")
            self.assertEqual(hints("notifications"), "Do not disturb")
            bus.policy.return_value = ("owner", {"mode": "screen"})
            bus.battery.return_value = {"IsPresent": True, "Percentage": 50}
            self.assertEqual(hints("power"), "50% · Keep screen on")
            bus.profiles.assert_not_called()
            bus._call.side_effect = Unavailable("absent")
            self.assertEqual(hints("network"), "")
            with patch.dict(system.os.environ, {"PULSE_SERVER": "tcp:other-host"}):
                self.assertEqual(hints("audio"), "")
            command.assert_not_called()

    def test_display_summary_counts_active_outputs_without_reading_hardware(self):
        with patch.dict(system.os.environ, {"NIRI_SOCKET": "/private/fixture"}), \
                patch.object(system, "_read", return_value={"a": {"current_mode": 0},
                                                            "b": {"current_mode": None}}) as command:
            self.assertEqual(system._display(), "1 active")
            command.assert_called_once_with(["niri", "msg", "--json", "outputs"])


if __name__ == "__main__":
    unittest.main()
