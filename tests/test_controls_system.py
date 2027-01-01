"""System is a directory into the direct pickers, never an action interpreter."""

import importlib.util
from pathlib import Path
import select
import socket
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "components/desktop/lib"))
from bryan_linux_controls import rofi, runtime, system
from bryan_linux_controls.controls import Unavailable
from bryan_linux_controls.model import TargetRef, Utility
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

    def test_task_search_uses_labels_even_when_status_or_availability_changes(self):
        app, backend = self.open_directory()
        backend._hints["network"] = "Audio"
        targets = {t.ref.stable_id: t for t in backend.snapshot().targets}
        network = rofi.row_for_target(targets["network"], app.appearance)
        self.assertIn("Audio", network.display)
        self.assertNotIn("Audio", network.meta)
        power = rofi.row_for_target(targets["power"], app.appearance)
        for label in (*system.MODES.values(), *system.PROFILE_NAMES.values()):
            self.assertIn(label, power.meta)
        self.assertLess(list(targets).index("session"), list(targets).index("power"))
        with patch.object(system, "external_command", return_value=None):
            session, _ = system.SystemBackend().inspect_target(TargetRef("control", "session"))
        self.assertIn("suspend", rofi.row_for_target(session, app.appearance).meta)

    def test_missing_optional_command_keeps_directory_open(self):
        with patch.object(system.Status, "collect", return_value={}), patch.object(system, "external_command", return_value=None):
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

    @unittest.skipUnless(importlib.util.find_spec("gi"), "requires system Python with PyGObject")
    def test_directory_refresh_and_reopen_finish_while_bus_handshake_is_stalled(self):
        # A fresh interpreter keeps Gio's shared connections out of the test
        # runner. The private listener never replies, including during cleanup.
        code = textwrap.dedent("""
            from test_rofi_controls import initial_app, callback, selected_target
            from bryan_linux_controls.model import Utility, TargetRef
            from bryan_linux_controls.runtime import RuntimeLease
            from bryan_linux_controls.system import SystemBackend

            for _ in range(2):
                lease = RuntimeLease()
                directory, app, backend = initial_app(Utility.SYSTEM, SystemBackend())
                try:
                    assert len(app._inventory.targets) == 7
                    ref = selected_target(TargetRef("control", "audio"))
                    assert "Network" in callback(app, 10, ref)
                    assert callback(app, 1, ref) is None and app.launch_control == "audio"
                finally:
                    backend.close()
                    directory.cleanup()
                    lease.close()
        """)
        for bus in ("SYSTEM", "SESSION"):
            with self.subTest(bus=bus), tempfile.TemporaryDirectory() as tmp, socket.socket(socket.AF_UNIX) as peer:
                path = str(Path(tmp) / "stalled")
                peer.bind(path)
                peer.listen(32)
                env = dict(HOME=tmp, XDG_RUNTIME_DIR=tmp, PATH="/usr/bin:/bin", LANG="C.UTF-8",
                           DBUS_SYSTEM_BUS_ADDRESS="unix:path=" + tmp + "/absent-system",
                           DBUS_SESSION_BUS_ADDRESS="unix:path=" + tmp + "/absent-session")
                env["DBUS_" + bus + "_BUS_ADDRESS"] = "unix:path=" + path
                subprocess.run([sys.executable, "-B", "-c", code], cwd=Path(__file__).parent, env=env,
                               stdin=subprocess.DEVNULL, timeout=5, check=True)
                self.assertTrue(select.select([peer], [], [], 0)[0], "the private handshake was never attempted")

    def test_expired_status_budget_prevents_a_second_audio_command(self):
        with patch.object(system.time, "monotonic", return_value=1.0), patch.object(system.subprocess, "run") as run:
            with self.assertRaises(Unavailable):
                system._read(["pactl", "get-sink-volume"], 0.9)
            run.assert_not_called()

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
            self.assertEqual(command.call_args.args[0], ["niri", "msg", "--json", "outputs"])


if __name__ == "__main__":
    unittest.main()
