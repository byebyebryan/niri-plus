"""Searchable, on-demand directory. Every entry opens an existing control."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess

from .audio import NORMAL_VOLUME, _channels
from .controls import SimpleBackend, Unavailable, digest
from .model import Availability, DetailFact, TargetRef, TargetSnapshot, Utility
from .power import PowerBus, PROPS, PROFILE_NAMES
from .idle import MODES


PICKERS = ("network", "bluetooth", "audio", "display", "power")
ENTRIES = {
    "network": ("Wi-Fi, Ethernet and saved networks", "wifi wireless internet connection"),
    "bluetooth": ("Connect, pair or forget devices", "bt bluez keyboard mouse headphones"),
    "audio": ("Outputs, microphones and playback", "sound volume mute input speakers streams headset"),
    "display": ("Brightness, scale and profiles", "screen backlight monitor layout resolution docking kanshi"),
    "power": ("Battery, profiles and keep awake", "idle sleep energy performance caffeine"),
    "notifications": ("Open the notification panel", "swaync do not disturb dnd alerts history"),
    "session": ("Lock, suspend, log out or shut down", "logout restart reboot shutdown away"),
}


def external_command(key):
    if key == "session":
        path = Path(__file__).resolve().parents[2] / "bin/desktop-session-menu"
        if path.is_file() and os.access(path, os.X_OK):
            return [str(path)]
    if key == "notifications" and (client := shutil.which("swaync-client")):
        return [client, "--skip-wait", "--open-panel"]
    return None


def _read(command):
    result = subprocess.run(command, check=True, timeout=0.35, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if len(result.stdout) > 1024 * 1024:
        raise ValueError
    return json.loads(result.stdout)


def _audio():
    # A directory lookup must never guess a remote audio server or autospawn
    # PulseAudio when the user has no local audio socket.
    path = Path(os.environ.get("XDG_RUNTIME_DIR", "")) / "pulse/native"
    server = os.environ.get("PULSE_SERVER", "unix:" + str(path))
    if server not in (str(path), "unix:" + str(path)) or not path.is_absolute() or not path.is_socket():
        return ""
    prefix = ["pactl", "--server=unix:" + str(path), "--format=json"]
    if _read([*prefix, "get-sink-mute", "@DEFAULT_SINK@"])["mute"]:
        return "Muted"
    channels = _channels(_read([*prefix, "get-sink-volume", "@DEFAULT_SINK@"]))
    return f"{round(max(channels) * 100 / NORMAL_VOLUME)}%" if channels else ""


def _display():
    if not os.environ.get("NIRI_SOCKET"):
        return ""
    outputs = _read(["niri", "msg", "--json", "outputs"])
    count = sum(row.get("current_mode") is not None for row in outputs.values())
    return f"{count} active"


class Status:
    """One short observation per entry. Failed hints never block opening it."""

    def __init__(self):
        self.bus = PowerBus(timeout=300)

    def network(self):
        name = "org.freedesktop.NetworkManager"
        path = "/org/freedesktop/NetworkManager"
        connection = self.bus._call(False, name, path, PROPS, "Get", "(ss)", (name, "PrimaryConnection"))[0]
        if connection == "/":
            return "No primary connection"
        return self.bus._call(False, name, connection, PROPS, "Get", "(ss)", (name + ".Connection.Active", "Id"))[0]

    def bluetooth(self):
        objects = self.bus._call(False, "org.bluez", "/", "org.freedesktop.DBus.ObjectManager",
                                 "GetManagedObjects", "()", ())[0]
        adapters = [obj["org.bluez.Adapter1"] for obj in objects.values() if "org.bluez.Adapter1" in obj]
        if not adapters:
            return ""
        if not any(adapter.get("Powered") for adapter in adapters):
            return "Off"
        count = sum(bool(obj.get("org.bluez.Device1", {}).get("Connected")) for obj in objects.values())
        return f"{count} connected" if count else "On"

    def notifications(self):
        name = "org.erikreider.swaync.cc"
        dnd = self.bus._call(True, name, "/org/erikreider/swaync/cc", name, "GetDnd", "()", ())[0]
        return "Do not disturb" if dnd else "Alerts on"

    def power(self):
        parts = []
        try:
            data = self.bus.battery()
            if data.get("IsPresent") and 0 <= data["Percentage"] <= 100:
                parts.append(f'{data["Percentage"]:.0f}%')
        except Unavailable:
            pass
        try:
            active = MODES.get(self.bus.policy()[1]["mode"])
            if active:
                return " · ".join([*parts, active])
        except Unavailable:
            pass
        try:
            parts.append(PROFILE_NAMES[self.bus.profiles()[2]["ActiveProfile"]])
        except Unavailable:
            pass
        return " · ".join(parts)

    audio = staticmethod(_audio)
    display = staticmethod(_display)

    def __call__(self, key):
        try:
            return " ".join(getattr(self, key)().split())[:96].replace("\0", "")
        except (Unavailable, AttributeError, OSError, ValueError, TypeError, KeyError, IndexError, subprocess.SubprocessError):
            return ""


class SystemBackend(SimpleBackend):
    utility = Utility.SYSTEM
    notice = "Open a control or search by task"

    def __init__(self, *, fixture=False):
        super().__init__()
        self.fixture = fixture
        self._hints = {}
        if fixture:
            samples = dict(network="Studio", bluetooth="1 connected", audio="45%", display="2 active",
                           power="76% · Balanced", notifications="Do not disturb")
            self.status = lambda key: samples.get(key, "")
        else:
            self.status = Status()

    def _row(self, key, hint):
        summary, terms = ENTRIES[key]
        available = self.fixture or key in PICKERS or bool(external_command(key))
        if not available:
            summary = "Requires swaync-client" if key == "notifications" else "Requires desktop-session-menu"
        facts = [DetailFact("Control", summary)]
        if hint and available:
            facts.append(DetailFact("Status", hint))
        return TargetSnapshot(
            TargetRef("control", key), key.title(), summary,
            Availability.AVAILABLE if available else Availability.UNAVAILABLE,
            digest(key, hint, available), (hint or summary) if available else "Unavailable",
            filter_terms=(terms,), facts=tuple(facts),
        ), ()

    def rows(self):
        keys = [key for key in ENTRIES if key != "session"]
        with ThreadPoolExecutor(max_workers=len(keys)) as pool:
            self._hints = dict(zip(keys, pool.map(self.status, keys)))
        return [self._row(key, self._hints.get(key, "")) for key in ENTRIES]

    def inspect_target(self, ref):
        if ref.kind != "control" or ref.stable_id not in ENTRIES:
            return None, ()
        # Open rechecks command availability without repeating service probes.
        return self._row(ref.stable_id, self._hints.get(ref.stable_id, ""))
