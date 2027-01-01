"""On-demand backlight and monitor controls with bounded, reversible layout changes."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import subprocess
import uuid

from .controls import SimpleBackend, Unavailable, digest
from .layout import Guard, Layout, LayoutError, NAME, TRIAL_SECONDS, _matches
from .model import (
    ActionKind, ActionSpec, Availability, DetailFact, OperationResult, PendingRef, ResultKind,
    TargetRef, TargetSnapshot, Utility,
)


@dataclass(frozen=True)
class Light:
    kind: str
    name: str
    device: str
    identity: str
    adjustable: bool = True


def _percent(value, maximum):
    return max(1 if value else 0, round(value * 100 / maximum))


def _levels(current, maximum):
    if not 0 <= current <= maximum or not 1 <= maximum <= 2**31 - 1:
        raise Unavailable("Brightness range unavailable.")
    return current, maximum


class Lights:
    """Address one Linux backlight or a connector's uniquely mapped DDC bus."""

    def __init__(self, root=Path("/sys/class"), runner=subprocess.run):
        self.root = root
        self.runner = runner

    def panels(self):
        for path in sorted((self.root / "backlight").glob("*")):
            try:
                if NAME.fullmatch(path.name):
                    ref = Light("backlight", path.name, path.name, digest(str(path.resolve()), path.stat().st_ino),
                                adjustable=bool(shutil.which("brightnessctl")))
                    yield ref, self.read(ref)
            except (OSError, Unavailable, ValueError):
                continue

    def external(self, name):
        if not NAME.fullmatch(name) or not shutil.which("ddcutil"):
            return None
        paths = [p for p in (self.root / "drm").glob(f"card[0-9]*-{name}")
                 if re.fullmatch(r"card\d+-" + re.escape(name), p.name)]
        if len(paths) != 1:
            return None
        path = paths[0]
        try:
            if (path / "status").read_text().strip() != "connected":
                return None
            device = (path / "ddc").resolve(strict=True)
            bus = re.fullmatch(r"i2c-(\d+)", device.name)
            edid = (path / "edid").read_bytes()
            if bus and len(edid) >= 128:
                for link in (self.root / "drm").glob("card[0-9]*-*/ddc"):
                    if (link.parent != path and link.resolve() == device
                            and (link.parent / "status").read_text().strip() == "connected"):
                        return None
                return Light("ddc", name, bus[1], digest(path.name, path.stat().st_ino,
                                                          device.stat().st_ino, edid.hex()))
        except (OSError, RuntimeError, ValueError):
            pass
        return None

    def _command(self, *args):
        try:
            result = self.runner(args, capture_output=True, check=True, timeout=4, stdin=subprocess.DEVNULL)
            return result.stdout.decode().strip()
        except (subprocess.SubprocessError, OSError, UnicodeError) as error:
            raise Unavailable("Brightness request failed. Check device access and monitor support.") from error

    def read(self, light):
        if light.kind == "backlight":
            path = self.root / "backlight" / light.name
            try:
                if digest(str(path.resolve()), path.stat().st_ino) != light.identity:
                    raise Unavailable("The backlight changed.")
                return _levels(int((path / "brightness").read_text()), int((path / "max_brightness").read_text()))
            except (OSError, ValueError) as error:
                raise Unavailable("Backlight unavailable.") from error
        if self.external(light.name) != light:
            raise Unavailable("The external display changed.")
        raw = self._command("ddcutil", "--bus", light.device, "--brief", "getvcp", "10")
        value = re.fullmatch(r"VCP\s+10\s+C\s+(\d{1,8})\s+(\d{1,8})", raw)
        if not value:
            raise Unavailable("The monitor did not report brightness over DDC/CI.")
        return _levels(int(value[1]), int(value[2]))

    def adjust(self, light, delta):
        current, maximum = self.read(light)
        step = max(1, round(maximum * 0.05))
        desired = min(maximum, max(1, current + delta * step)) if delta else current
        if delta < 0 and not current:
            desired = current
        if delta and current != desired:
            if light.kind == "backlight":
                self._command("brightnessctl", "--class=backlight", "--device=" + light.device, "set", str(desired))
            else:
                if self.external(light.name) != light:
                    raise Unavailable("Monitor changed before adjustment.")
                self._command("ddcutil", "--bus", light.device, "setvcp", "10", str(desired))
            current, maximum = self.read(light)
            if current != desired:
                raise Unavailable("Brightness change could not be verified. Refresh before retrying.")
        return _percent(current, maximum)


def _light_actions(light):
    actions = []
    missing = not light.adjustable
    if light.kind == "ddc":
        actions.append(ActionSpec("brightness-read", "Read brightness", ActionKind.OPERATION,
                                  {"delta": 0}, description="Query this monitor over DDC/CI", quick=True))
    for suffix, step, label in (("up", 1, "+5%"), ("down", -1, "−5%")):
        actions.append(ActionSpec("brightness-" + suffix, "Brightness " + label, ActionKind.OPERATION,
                                  {"delta": step}, enabled=not missing,
                                  disabled_reason="Requires brightnessctl" if missing else "",
                                  description="Press Enter again to repeat", quick=True))
    return actions


def _label(kind, value):
    if kind == "scale":
        return f"Scale {float(value) * 100:g}%"
    if kind == "mode":
        size, rate = value.split("@")
        return f"{size.replace('x', ' × ')} · {float(rate):g} Hz"
    return value


def _options(layout, kind, name):
    current = layout.value(kind, name)
    for value in layout.options(kind, name):
        if _matches(kind, current, value):
            continue
        yield ActionSpec(f"{kind}-" + digest(value)[:16], _label(kind, value), ActionKind.OPERATION,
                         {"kind": kind, "name": name or "kanshi", "value": value},
                         description=f"Preview for {TRIAL_SECONDS} seconds · Reverts unless kept")


class DisplayBackend(SimpleBackend):
    utility = Utility.DISPLAY
    notice = "Try a layout for 15 seconds. Keep it or let it revert."

    def __init__(self, read=Layout.read, guard=Guard, lights=None):
        super().__init__()
        self.read_layout, self.guard = read, guard
        self.lights = lights or Lights()
        self._lights = {}
        self._trial = None

    def rows(self):
        self._lights.clear()
        rows = []
        for light, (value, maximum) in self.lights.panels():
            ref = TargetRef("backlight", light.identity)
            self._lights[ref] = light
            percent = _percent(value, maximum)
            target = TargetSnapshot(ref, "Panel brightness", light.name, Availability.AVAILABLE,
                                    digest(light.identity, light.adjustable, value, maximum), f"{percent}%",
                                    facts=(DetailFact("Backlight", light.name), DetailFact("Brightness", f"{percent}%")),
                                    filter_terms=("laptop", "internal", "brightness"))
            rows.append((target, tuple(_light_actions(light))))
        try:
            layout = self.read_layout()
        except LayoutError as error:
            if not rows:
                raise Unavailable(str(error)) from error
            self.notice = f"{error} Backlight controls are still available."
            return rows
        self.notice = type(self).notice if layout.outputs else "No Niri outputs reported."
        if layout.profiles:
            ref = TargetRef("display-profile", "kanshi")
            current = layout.profiles["current"]
            actions = tuple(_options(layout, "profile", ""))
            safe = layout.can_restore_profile()
            reason = "Kanshi checks the connected outputs" if safe else "Cannot safely restore the current layout"
            rows.append((TargetSnapshot(
                ref, "Profiles", current if safe else reason,
                Availability.AVAILABLE if safe else Availability.UNAVAILABLE, layout.revision, "Kanshi",
                filter_terms=("arrangement", "dock", "layout", *layout.profiles["names"][:29]),
                facts=(DetailFact("Current profile", current), DetailFact("Switching", reason)),
            ), actions))
        for name, item in layout.outputs.items():
            ref = TargetRef("display", digest(layout.topology, name))
            active = layout.active.get(name)
            label = str(item.get("model") or "Display")[:96]
            facts = [DetailFact("Connector", name), DetailFact("Model", label)]
            actions = []
            light = None
            summary = "Disabled"
            if active:
                mode, scale = _label("mode", active["mode"]), _label("scale", active["scale"])
                summary = f"{mode} · {scale}"
                facts.extend((DetailFact("Mode", mode), DetailFact("Scale", scale.removeprefix("Scale "))))
                light = self.lights.external(name)
                if light:
                    self._lights[ref] = light
                    actions.extend(_light_actions(light))
                    facts.append(DetailFact("Brightness", "DDC/CI available to query"))
                for kind in ("scale", "mode"):
                    actions.extend(_options(layout, kind, name))
            target = TargetSnapshot(
                ref, f"{label} · {name}", summary, Availability.AVAILABLE,
                digest(layout.revision, light.identity if light else None), state={"layout": layout.revision},
                status="Enabled" if active else "Off", facts=tuple(facts),
                filter_terms=("monitor", "output", "resolution", "scale", "refresh rate",
                              "brightness" if ref in self._lights else name),
            )
            rows.append((target, tuple(actions)))
        return rows

    def apply(self, target, action):
        if self._trial:
            raise Unavailable("Review the current display preview first.")
        if action.action_id.startswith("brightness-"):
            light = self._lights[target.ref]
            level = self.lights.adjust(light, action.parameters["delta"])
            return OperationResult(ResultKind.COMPLETE, f"Brightness · {level}%")
        p = action.parameters
        try:
            guard = self.guard(target.state.get("layout", target.revision), p["kind"], p["name"], p["value"])
        except LayoutError as error:
            raise Unavailable(str(error)) from error
        handle = PendingRef(uuid.uuid4().hex, target.ref, 1)
        self._trial = handle, guard, action.label
        return self.refresh(handle)

    def refresh(self, pending):
        if self._trial and self._trial[0] == pending:
            _, guard, label = self._trial
            seconds = guard.remaining()
            if seconds:
                return OperationResult(ResultKind.PENDING, f"{label} · Reverts in {seconds} s", pending=pending)
        return self.cancel(pending)

    def finish_preview(self, pending, keep):
        if not self._trial or self._trial[0] != pending:
            return OperationResult(ResultKind.ERROR, "This display preview has ended.")
        _, guard, _ = self._trial
        self._trial = None
        try:
            result = guard.finish(keep)
            message = "Display change kept." if result == "kept" else "Previous display setting restored."
            return OperationResult(ResultKind.COMPLETE, message)
        except LayoutError as error:
            return OperationResult(ResultKind.ERROR, str(error))

    def cancel(self, pending):
        return self.finish_preview(pending, False)

    def close(self):
        if self._trial:
            self.cancel(self._trial[0])
        super().close()
