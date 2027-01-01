"""Read live UPower, power-profiles-daemon and the session idle supervisor on demand."""

from __future__ import annotations

import json
from math import ceil, isfinite

from . import idle
from .controls import Bus, SimpleBackend, Unavailable, digest
from .model import (
    ActionKind, ActionSpec, Availability, DetailFact, OperationResult, ResultKind,
    TargetRef, TargetSnapshot, Utility,
)


PROPS = "org.freedesktop.DBus.Properties"
UPOWER = "org.freedesktop.UPower"
PROVIDERS = (
    ("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles"),
    ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles"),
)
PROFILE_NAMES = {"power-saver": "Power saver", "balanced": "Balanced", "performance": "Performance"}


class PowerBus(Bus):
    """Address observed owners directly. Never auto-start a service on menu open."""

    def battery(self):
        owner = self._owner(UPOWER)
        path = self._call(False, owner, "/org/freedesktop/UPower", UPOWER, "GetDisplayDevice", "()", ())[0]
        return self._call(False, owner, path, PROPS, "GetAll", "(s)", (UPOWER + ".Device",))[0]

    def profiles(self):
        for iface, path in PROVIDERS:
            try:
                owner = self._owner(iface)
            except Unavailable:
                continue
            data = self._call(False, owner, path, PROPS, "GetAll", "(s)", (iface,))[0]
            return owner, iface, data
        raise Unavailable("Power profiles are unavailable.")

    def set_profile(self, owner, iface, profile):
        if self._owner(iface) != owner:
            raise Unavailable("Power profile service changed. Refresh and choose again.")
        self._call(False, owner, dict(PROVIDERS)[iface], PROPS, "Set", "(ssv)",
                   (iface, "ActiveProfile", self.GLib.Variant("s", profile)))

    def policy(self):
        owner = self._owner(idle.bus_name(), True)
        reply = self._call(True, owner, idle.PATH, idle.INTERFACE, "Status", "()", ())
        return owner, json.loads(reply[0])

    def change(self, owner, revision, mode, seconds):
        if self._owner(idle.bus_name(), True) != owner:
            raise Unavailable("The idle service changed. Refresh and choose again.")
        self._call(True, owner, idle.PATH, idle.INTERFACE, "Change", "(ssu)", (revision, mode, seconds))


def _duration(seconds):
    if not seconds:
        return "Off"
    if seconds < 60:
        return f"{seconds} s"
    hours, minutes = divmod(ceil(seconds / 60), 60)
    if not hours:
        return f"{minutes} min"
    return f"{hours} h" + (f" {minutes} min" if minutes else "")


def _battery(data):
    if not data.get("IsPresent"):
        return None
    label = {1: "Charging", 2: "Discharging", 3: "Empty", 4: "Full", 5: "Waiting to charge",
             6: "Waiting to discharge"}.get(data.get("State"), "State unknown")
    value = data.get("Percentage")
    level = f"{value:g}%" if type(value) in (float, int) and 0 <= value <= 100 else "Charge unknown"
    facts = [DetailFact("Charge", level), DetailFact("State", label)]
    seconds = data.get({"Discharging": "TimeToEmpty", "Charging": "TimeToFull"}.get(label))
    if type(seconds) is int and seconds > 0:
        label += " · " + _duration(seconds) + (" to full" if label == "Charging" else " remaining")
        facts.append(DetailFact("Estimate", _duration(seconds)))
    for key, title, unit in (("Energy", "Energy", " Wh"), ("EnergyFull", "Full charge", " Wh"),
                             ("EnergyFullDesign", "Design capacity", " Wh"), ("EnergyRate", "Power", " W"),
                             ("Capacity", "Battery health", "%"), ("ChargeCycles", "Charge cycles", "")):
        value = data.get(key)
        if type(value) in (int, float) and isfinite(value) and value > 0:
            facts.append(DetailFact(title, f"{value:g}{unit}"))
    return TargetSnapshot(TargetRef("battery", "display-device"), "Battery", label, Availability.AVAILABLE,
                          digest(data), level, facts=tuple(facts), filter_terms=("charging", "health")), ()


def _profiles(owner, iface, data):
    supported = [p.get("Profile") for p in data.get("Profiles", []) if isinstance(p, dict)]
    active = data.get("ActiveProfile")
    if active not in PROFILE_NAMES or active not in supported:
        raise Unavailable("Power profile unknown.")
    held = bool(data.get("ActiveProfileHolds"))
    limited = data.get("PerformanceDegraded") or data.get("PerformanceInhibited")
    facts = [DetailFact("Current profile", PROFILE_NAMES[active])]
    if held:
        facts.append(DetailFact("Profile hold", "An application is requesting a power profile"))
    if limited:
        facts.append(DetailFact("Performance limited", str(limited)[:160]))
    actions = []
    for name, label in PROFILE_NAMES.items():
        if name not in supported:
            continue
        reason = "Current profile" if name == active else "An application holds a profile" if held else ""
        if name == "performance" and name != active and data.get("PerformanceInhibited"):
            reason = "Performance is temporarily unavailable"
        description = {"balanced": "Balance speed and battery use", "performance": "Favor speed over battery life",
                       "power-saver": "Reduce power use"}[name]
        actions.append(ActionSpec("profile-" + name, label, ActionKind.OPERATION, {"profile": name},
                                  enabled=not reason, disabled_reason=reason, description=description, quick=True))
    profile = TargetSnapshot(
        TargetRef("power-profile", "platform"), "Power profile", "Application hold" if held else
        "Performance limited" if limited else "Choose a profile", Availability.AVAILABLE,
        digest(owner, iface, supported, active, held, limited), PROFILE_NAMES[active],
        facts=tuple(facts), state=dict(owner=owner, iface=iface, profile=active),
        filter_terms=tuple(PROFILE_NAMES[n] for n in PROFILE_NAMES if n in supported),
    )
    return profile, tuple(actions)


def _idle_rows(owner, policy):
    mode, remaining = policy["mode"], policy["remaining"]
    if mode not in (*idle.MODES, "normal"):
        raise Unavailable("Idle state unknown.")
    source = {"ac": "External power", "battery": "On battery"}[policy["source"]]
    revision = digest(owner, {k: v for k, v in policy.items() if k != "remaining"})
    time_left = "Until cancelled" if remaining is None else _duration(remaining) + " left"
    active = idle.MODES.get(mode)
    monitor = "Paused" if mode == "screen" else _duration(policy["monitor"])
    suspend = "Paused" if active else _duration(policy["suspend"])
    facts = [DetailFact("Power source", source), DetailFact("Display sleep", monitor),
             DetailFact("Idle suspend", suspend), DetailFact("Automatic lock", _duration(policy["lock"]))]
    if policy["closed"] is not None:
        facts.append(DetailFact("Battery with lid closed", _duration(policy["closed"])))
    if active:
        facts.append(DetailFact("Temporary override", f"{active} · {time_left}"))
    if not policy["allowed"]:
        facts.append(DetailFact("Keep awake unavailable", "Check the lid and current sleep state"))
    rows = []
    for choice, title in idle.MODES.items():
        actions = []
        selected = mode == choice
        if selected:
            actions.append(ActionSpec("normal", "Resume normal idle policy", ActionKind.OPERATION,
                                      {"mode": "normal", "seconds": 0}, description="End the current override", quick=True))
        description = ("Allow the display to sleep" if choice == "awake" else "Also pause idle suspend")
        if policy["allowed"]:
            for duration, label in idle.DURATIONS.items():
                confirm = duration == 0 or (active and not selected)
                review = f"{title} · {label.lower()}. " + (f"Replaces {active.lower()}. " if active else "")
                actions.append(ActionSpec(
                    f"hold-{duration}", label, ActionKind.CONFIRM if confirm else ActionKind.OPERATION,
                    {"mode": choice, "seconds": duration},
                    confirmation=review + "Ends on lid close or sleep." if confirm else "",
                    description=description, quick=not confirm,
                ))
        summary = time_left if selected else description if policy["allowed"] else "Check lid and sleep state"
        status = "Active" if selected else "Off" if policy["allowed"] else "Unavailable"
        if choice == "awake" and mode == "screen":
            status, summary = "Included", "Keep screen on also pauses idle suspend"
        target = TargetSnapshot(
            TargetRef("idle-override", choice), title, summary, Availability.AVAILABLE, revision,
            status, active=selected,
            filter_terms=("keep awake", "caffeine", "idle", "sleep"), facts=tuple(facts),
            state=dict(owner=owner, revision=policy["revision"], mode=mode),
        )
        rows.append((target, tuple(actions)))
    # An included override can mention the active one in its description.
    # Put the actual active choice ahead of such incidental matches.
    rows.sort(key=lambda row: not row[0].active)
    rows.append((TargetSnapshot(
        TargetRef("idle-policy", "current"), "Idle policy", "Display " + monitor
        + " · Suspend " + suspend, Availability.AVAILABLE, revision, source,
        facts=tuple(facts), filter_terms=("lock", "sleep", "lid", "timeouts"),
    ), ()))
    return rows


class PowerBackend(SimpleBackend):
    utility = Utility.POWER
    notice = "Temporary overrides leave locking and manual sleep available."

    def __init__(self, peer=None):
        super().__init__()
        self.peer = peer or PowerBus()

    def rows(self):
        rows = []
        try:
            rows.append(_profiles(*self.peer.profiles()))
        except (Unavailable, KeyError, ValueError, TypeError):
            rows.append((TargetSnapshot(TargetRef("power-profile", "platform"), "Power profile",
                                        "Check power-profiles-daemon", Availability.UNAVAILABLE,
                                        "absent", "Unavailable"), ()))
        # Keep the Battery title ahead of the "On battery" policy summary.
        try:
            battery = _battery(self.peer.battery())
            if battery:
                rows.append(battery)
        except (Unavailable, KeyError, ValueError, TypeError):
            pass
        try:
            rows.extend(_idle_rows(*self.peer.policy()))
        except (Unavailable, KeyError, ValueError, TypeError):
            rows.append((TargetSnapshot(TargetRef("idle-policy", "current"), "Keep awake",
                                        "Requires the matching desktop-power idle service",
                                        Availability.UNAVAILABLE, "absent", "Unavailable"), ()))
        return rows

    def apply(self, target, action):
        state = target.state
        if target.ref.kind == "power-profile":
            desired = action.parameters["profile"]
            self.peer.set_profile(state["owner"], state["iface"], desired)
            observed = self.target(target.ref)
            if (not observed or observed.state.get("owner") != state["owner"]
                    or observed.state.get("profile") != desired):
                raise Unavailable("Could not verify the new profile. Refresh before retrying.")
            return OperationResult(ResultKind.COMPLETE, f"Using {PROFILE_NAMES[desired]}.", observed)
        desired = action.parameters["mode"]
        self.peer.change(state["owner"], state["revision"], desired, action.parameters["seconds"])
        observed = self.target(target.ref)
        if (not observed or observed.state.get("owner") != state["owner"]
                or observed.state.get("mode") != desired or observed.state.get("revision") == state["revision"]):
            raise Unavailable("Could not verify the override. Refresh before retrying.")
        message = "Normal idle policy restored." if desired == "normal" else f"{idle.MODES[desired]} · {observed.summary}"
        return OperationResult(ResultKind.COMPLETE, message, observed)
