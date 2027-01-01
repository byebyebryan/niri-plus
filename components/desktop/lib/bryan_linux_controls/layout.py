"""One reversible display trial. The short-lived child owns both apply and rollback."""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import select
import stat
import subprocess
import sys
import time


TRIAL_SECONDS = 15
SCALES = (1, 1.25, 1.5, 1.75, 2)
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}")
TRANSFORMS = {
    "Normal": "normal", "_90": "90", "_180": "180", "_270": "270",
    "Flipped": "flipped", "Flipped90": "flipped-90", "Flipped180": "flipped-180", "Flipped270": "flipped-270",
}


class LayoutError(RuntimeError):
    pass


def _key(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _socket(path):
    if not path or not os.path.isabs(path):
        raise LayoutError("No active display session.")
    try:
        info = os.lstat(path)
    except OSError as error:
        raise LayoutError("Display session unavailable.") from error
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
        raise LayoutError("Display socket unavailable.")
    return info.st_dev, info.st_ino


def _command(*cmd):
    try:
        answer = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, check=True,
                                env=dict(os.environ, LC_ALL="C"), timeout=2)
        if len(answer.stdout) > 1024 * 1024:
            raise LayoutError("Display response too large.")
        return answer.stdout.decode().strip()
    except (subprocess.SubprocessError, OSError, UnicodeError) as error:
        raise LayoutError("Display request failed. Check the connected monitors and profile.") from error


def _profile_names(data):
    # A command in a profile cannot be undone by switching back. Refuse
    # indirect or scripted profiles instead of interpreting shell syntax.
    names = []
    for raw in data.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if re.search(r"\b(?:include|exec)\b", line):
            return ()
        match = re.fullmatch(r'profile\s+("?)([\w.-]+)\1\s*\{\s*(?:#.*)?', line)
        if match and NAME.fullmatch(match[2]):
            names.append(match[2])
    return tuple(names) if len(set(names)) == len(names) <= 128 else ()


def _profiles():
    config = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "kanshi/config"
    try:
        if not config.is_file():
            return None
        with config.open("rb") as source:
            data = source.read(128 * 1024 + 1)
        if len(data) > 128 * 1024:
            return None
        names = _profile_names(data.decode())
        if not names:
            return None
        display = os.environ.get("WAYLAND_DISPLAY", "")
        socket = _socket(os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""), display))
        status = _command("kanshictl", "status")
        current = status.removeprefix("Current profile: ")
        if current in names:
            # Scale/position-only profiles also work on fixed custom modes
            # (for example nested Niri), where a mode command is unavailable.
            changes_mode = bool(re.search(rb"\b(?:mode|modeline|enable|disable)\b", data))
            return dict(current=current, names=names, config=hashlib.sha256(data).hexdigest(),
                        socket=socket, changes_mode=changes_mode)
    except (OSError, UnicodeError, LayoutError):
        pass
    return None


def _mode(mode):
    width, height, rate = (mode[key] for key in ("width", "height", "refresh_rate"))
    if any(type(v) is not int or v <= 0 for v in (width, height, rate)):
        raise ValueError
    return f"{width}x{height}@{rate / 1000:.3f}"


class Layout:
    """Bind a trial to the compositor socket, output identities and selected settings."""

    def __init__(self, socket, outputs, profiles=None):
        self.outputs, self.profiles = outputs, profiles
        if not isinstance(outputs, dict) or len(outputs) > 64:
            raise LayoutError("Could not identify displays.")
        topology, settings = {}, {}
        self.active = {}
        try:
            for name, row in outputs.items():
                if not NAME.fullmatch(name) or row["name"] != name:
                    raise ValueError
                if not isinstance(row.get("modes"), list):
                    raise ValueError
                topology[name] = [row.get(k) for k in ("make", "model", "serial", "physical_size")]
                settings[name] = [row.get("current_mode"), row.get("modes"), row.get("logical")]
                index = row["current_mode"]
                if index is None:
                    continue
                if type(index) is not int or index < 0:
                    raise ValueError
                logical = row["logical"]
                scale = logical["scale"]
                if type(scale) not in (int, float) or not math.isfinite(scale) or not 0.1 <= scale <= 10:
                    raise ValueError
                xy = (logical.get("x"), logical.get("y"))
                position = xy if all(type(v) is int and -(2**31) <= v < 2**31 for v in xy) else None
                self.active[name] = dict(mode=_mode(row["modes"][index]), scale=str(scale),
                                         transform=TRANSFORMS.get(logical.get("transform")), position=position)
        except (ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
            raise LayoutError("Could not read the current display layout.") from error
        self.topology = _key([socket, topology])
        self.revision = _key([self.topology, settings, profiles])

    @classmethod
    def read(cls):
        path = os.environ.get("NIRI_SOCKET")
        socket = _socket(path)
        try:
            data = json.loads(_command("niri", "msg", "--json", "outputs"))
        except ValueError as error:
            raise LayoutError("Cannot read Niri outputs.") from error
        profiles = _profiles()
        if _socket(path) != socket:
            raise LayoutError("The display session changed.")
        return cls(socket, data, profiles)

    def value(self, kind, name):
        if kind == "profile":
            return self.profiles["current"] if self.profiles else None
        return self.active.get(name, {}).get(kind)

    def options(self, kind, name):
        if kind == "profile":
            return self.profiles["names"] if self.profiles and self.can_restore_profile() else ()
        if name not in self.active:
            return ()
        if kind == "scale":
            return tuple(map(str, SCALES))
        if kind == "mode" and not self.outputs[name].get("is_custom_mode"):
            modes = self.outputs[name]["modes"]
            try:
                return tuple(dict.fromkeys(_mode(m) for m in modes[:128]))
            except (KeyError, ValueError, TypeError):
                return ()
        return ()

    def can_restore_profile(self):
        # Replaying the profile alone discards per-output overrides. Keep
        # ordinary scale and brightness available if a profile is unsafe.
        return bool(self.profiles and self.active) and all(
            values["position"] is not None and values["transform"] is not None
            and (not self.profiles.get("changes_mode", True) or values["mode"] in self.options("mode", name))
            for name, values in self.active.items()
        )


def _set(kind, name, value):
    if kind == "profile":
        _command("kanshictl", "switch", value)
    elif kind == "position":
        # Negative coordinates are positional arguments, not CLI options.
        _command("niri", "msg", "output", name, "position", "set", "--", *map(str, value))
    else:
        _command("niri", "msg", "output", name, kind, value)


def _matches(kind, actual, expected):
    if kind == "scale" and actual is not None:
        # Niri rounds fractional scales to match integer logical dimensions.
        return abs(float(actual) - float(expected)) < 0.01
    return actual == expected


def _observe(before, kind, name, value):
    end = time.monotonic() + 1.5
    while True:
        current = Layout.read()
        if current.topology != before.topology:
            raise LayoutError("Displays changed. Check the new layout.")
        if kind == "profile" and current.profiles and any(
                before.profiles[key] != current.profiles[key] for key in ("socket", "config")):
            raise LayoutError("Kanshi configuration changed. Check the current layout.")
        if current.active and _matches(kind, current.value(kind, name), value):
            return current
        if time.monotonic() >= end:
            raise LayoutError("Could not verify the requested display setting.")
        time.sleep(0.08)


def _remaining(deadline):
    return max(0, deadline - time.clock_gettime(time.CLOCK_BOOTTIME))


def _ask(deadline):
    print(json.dumps({"deadline": deadline}), flush=True)
    ready, _, _ = select.select([sys.stdin], [], [], _remaining(deadline))
    return bool(ready and os.read(sys.stdin.fileno(), 1) == b"K" and _remaining(deadline))


def _restore_adjustments(before, restored):
    """Switching a profile can also reset previously kept per-output changes."""
    if restored.active.keys() != before.active.keys() or restored.profiles != before.profiles:
        raise LayoutError("The earlier display profile could not be fully restored. Check Displays.")
    # Finish changes that affect logical dimensions before placing outputs.
    for kind in ("mode", "transform", "scale", "position"):
        for output in before.active:
            value = before.value(kind, output)
            if restored.value(kind, output) == value:
                continue
            if kind == "mode" and value not in restored.options(kind, output):
                raise LayoutError("The previous mode is no longer available. Check Displays.")
            if (Layout.read().revision != restored.revision or restored.profiles != before.profiles
                    or restored.active.keys() != before.active.keys()):
                raise LayoutError("Displays changed while restoring. Check the current layout.")
            _set(kind, output, value)
            restored = _observe(before, kind, output, value)
    return restored


def trial(revision, kind, name, value, ask=_ask):
    before = Layout.read()
    if before.revision != revision or value not in before.options(kind, name):
        raise LayoutError("Display state changed. Choose again.")
    old = before.value(kind, name)
    if old is None or _matches(kind, old, value):
        raise LayoutError("Choose a different setting.")
    applied = None
    keep = False
    try:
        _set(kind, name, value)
        applied = _observe(before, kind, name, value)
        deadline = time.clock_gettime(time.CLOCK_BOOTTIME) + TRIAL_SECONDS
        if ask(deadline) and _remaining(deadline) and Layout.read().revision == applied.revision:
            keep = True
            return "kept"
    finally:
        if not keep:
            current = Layout.read()
            if current.topology != before.topology or (applied and applied.revision != current.revision):
                raise LayoutError("Display state changed externally. Check the current layout.")
            if current.revision != before.revision:
                # A timed-out native request may have applied before its client
                # exited. Only undo a result we can attribute to this request.
                if not applied and not _matches(kind, current.value(kind, name), value):
                    raise LayoutError("Display state changed externally. Check the current layout.")
                if kind == "profile" and (not current.profiles or any(
                        before.profiles[k] != current.profiles[k] for k in ("socket", "config"))):
                    raise LayoutError("Kanshi configuration changed. Check the current layout.")
                _set(kind, name, old)
                restored = _observe(before, kind, name, old)
                if kind == "profile" and restored.revision != before.revision:
                    restored = _restore_adjustments(before, restored)
                if restored.revision != before.revision:
                    raise LayoutError("Previous layout not fully restored. Check Displays.")
    return "reverted"


class Guard:
    """A lost editor pipe is always a vote to revert, even during startup."""

    def __init__(self, revision, kind, name, value):
        try:
            self.process = subprocess.Popen(
                [sys.executable, "-IB", str(Path(__file__).resolve()), revision, kind, name, value],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True,
                bufsize=0,
            )
        except OSError as error:
            raise LayoutError("Could not start the display preview guard.") from error
        try:
            ready, _, _ = select.select([self.process.stdout], [], [], 9)
            if not ready:
                raise LayoutError("Display preview timed out. Check the current layout.")
            result = json.loads(self.process.stdout.readline())
            if "deadline" not in result:
                raise LayoutError(result.get("error", "Preview failed. Check Displays."))
            self.deadline = result["deadline"]
        except (OSError, ValueError, LayoutError) as error:
            try:
                self.finish(False)
            except LayoutError:
                pass
            if isinstance(error, LayoutError):
                raise
            raise LayoutError("Display preview unavailable.") from error

    def remaining(self):
        return 0 if self.process.poll() is not None else math.ceil(_remaining(self.deadline))

    def finish(self, keep):
        try:
            output, _ = self.process.communicate(b"K" if keep else b"R", timeout=9)
            result = json.loads(output)
            if "error" in result:
                raise LayoutError(result["error"])
            return result["result"]
        except (OSError, KeyError, ValueError, subprocess.TimeoutExpired) as error:
            # Never kill a child that may still be restoring the old setting.
            self.process.stdin.close()
            raise LayoutError("Could not verify the display result. Check the current layout.") from error


if __name__ == "__main__":
    try:
        print(json.dumps({"result": trial(*sys.argv[1:])}), flush=True)
    except LayoutError as error:
        print(json.dumps({"error": str(error)}), flush=True)
