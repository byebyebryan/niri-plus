"""Temporary idle choices, owned in memory by the existing desktop-power process."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
import time
import uuid

INTERFACE = "org.niriplus.Idle1"
PATH = "/org/niriplus/Idle1"
DURATIONS = {900: "15 minutes", 1800: "30 minutes", 3600: "1 hour", 7200: "2 hours", 0: "Until cancelled"}
MODES = {"awake": "Prevent idle suspend", "screen": "Keep screen on"}
XML = f"""
<node>
  <interface name="{INTERFACE}">
    <method name="Status"><arg type="s" direction="out"/></method>
    <method name="Change">
      <arg type="s" direction="in" name="revision"/>
      <arg type="s" direction="in" name="mode"/>
      <arg type="u" direction="in" name="seconds"/>
      <arg type="s" direction="out"/>
    </method>
  </interface>
</node>
"""


def bus_name():
    # Two independent graphical sessions must not change one another's timers.
    display = os.environ.get("WAYLAND_DISPLAY", "")
    return INTERFACE + ".seat" + hashlib.sha256(display.encode()).hexdigest()[:16]


def _now():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


class Overrides:
    """One expiring choice. A change must name the exact previous choice."""

    def __init__(self, clock=_now):
        self.clock = clock
        self.mode = "normal"
        self.until = None
        self.revision = uuid.uuid4().hex

    def clear(self):
        if self.mode != "normal":
            self.mode = "normal"
            self.until = None
            self.invalidate()

    def invalidate(self):
        self.revision = uuid.uuid4().hex

    def reconcile(self, allowed):
        if not allowed or self.until is not None and self.clock() >= self.until:
            self.clear()

    def change(self, revision, mode, seconds, allowed):
        self.reconcile(allowed)
        if revision != self.revision:
            raise ValueError("The override changed")
        if type(seconds) is not int or seconds not in DURATIONS:
            raise ValueError("Invalid duration")
        if mode == "normal" and seconds == 0:
            self.clear()
            return
        if not allowed or mode not in MODES:
            raise ValueError("Override unavailable")
        self.mode = mode
        self.until = self.clock() + seconds if seconds else None
        self.invalidate()

    def status(self):
        remaining = None if self.until is None else max(0, int(self.until - self.clock() + 0.999))
        return dict(mode=self.mode, revision=self.revision, remaining=remaining)


@contextmanager
def serve(state, Gio, GLib):
    """Export on the existing GLib loop. Never activate another session owner."""
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    name = bus_name()
    node = Gio.DBusNodeInfo.new_for_xml(XML)

    def dispatch(_bus, _sender, _path, _iface, method, args, reply):
        try:
            status = state.control(*args.unpack()) if method == "Change" else state.control()
        except ValueError:
            reply.return_dbus_error(INTERFACE + ".Changed", "Refresh the idle policy before making a change")
        except Exception:
            # A failed timer transition must not leave the supervisor running
            # with a partial policy. Its next reconciliation checks child health.
            state.overrides.clear()
            state.repair = True
            reply.return_dbus_error(INTERFACE + ".Unavailable", "Idle controls unavailable")
        else:
            reply.return_value(GLib.Variant("(s)", (json.dumps(status),)))

    registration = bus.register_object(PATH, node.interfaces[0], dispatch, None, None)
    name_id = Gio.bus_own_name_on_connection(
        bus, name, Gio.BusNameOwnerFlags.DO_NOT_QUEUE, None,
        lambda *_: state.overrides.clear(),
    )
    try:
        yield
    finally:
        Gio.bus_unown_name(name_id)
        bus.unregister_object(registration)
