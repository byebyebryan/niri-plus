"""Synchronous controls with a bounded inventory and explicit, reviewed intent."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from threading import Timer

from .model import (
    ActionSpec, Availability, DetailsSnapshot, InventorySnapshot, OperationRequest,
    OperationResult, ResultKind, TargetRef, TargetSnapshot, Utility,
)


def digest(*values) -> str:
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


class Unavailable(RuntimeError):
    """Short, user-facing error without native command output."""


class Bus:
    """Bounded reads and owner-addressed calls without D-Bus service activation."""

    def __init__(self, timeout=1400):
        self.timeout = timeout
        self._cancellable = None
        try:
            from gi.repository import Gio, GLib
        except ImportError:
            self.Gio = None
        else:
            self.Gio, self.GLib = Gio, GLib

    @contextmanager
    def bounded(self):
        """Share one deadline across a group of calls, including bus setup."""
        if self.Gio is None or self._cancellable is not None:
            yield self._cancellable
            return
        cancel = self.Gio.Cancellable.new()
        timer = Timer(self.timeout / 1000, cancel.cancel)
        timer.start()
        self._cancellable = cancel
        try:
            yield cancel
        finally:
            self._cancellable = None
            timer.cancel()
            timer.join()

    def _call(self, session, name, path, interface, method, signature, args):
        if self.Gio is None:
            raise Unavailable("Install PyGObject for desktop bus access.")
        try:
            with self.bounded() as cancel:
                if cancel.is_cancelled():
                    raise Unavailable("The desktop bus did not respond in time.")
                bus = self.Gio.bus_get_sync(self.Gio.BusType.SESSION if session else self.Gio.BusType.SYSTEM, cancel)
                return bus.call_sync(name, path, interface, method, self.GLib.Variant(signature, args), None,
                                     self.Gio.DBusCallFlags.NO_AUTO_START, self.timeout, cancel).unpack()
        except self.GLib.Error as error:
            raise Unavailable("Service unavailable or request refused. Refresh to check.") from error

    def _owner(self, name, session=False):
        return self._call(session, "org.freedesktop.DBus", "/org/freedesktop/DBus",
                          "org.freedesktop.DBus", "GetNameOwner", "(s)", (name,))[0]


class SimpleBackend:
    """Each observation supplies rows together with the actions those rows permit."""

    utility: Utility
    notice = ""

    def __init__(self):
        self._results = {}

    def rows(self) -> list[tuple[TargetSnapshot, tuple[ActionSpec, ...]]]:
        raise NotImplementedError

    def snapshot(self, utility=None):
        try:
            targets = tuple(t for t, _ in self.rows())
            notice = self.notice
        except Unavailable as error:
            targets, notice = (), str(error)
        return InventorySnapshot(self.utility, digest([t.revision for t in targets]),
                                 datetime.now(timezone.utc).isoformat(), targets, notice)

    def inspect_target(self, ref: TargetRef):
        try:
            return next(((t, actions) for t, actions in self.rows() if t.ref == ref), (None, ()))
        except Unavailable:
            return None, ()

    def target(self, ref):
        return self.inspect_target(ref)[0]

    def actions(self, ref):
        return self.inspect_target(ref)[1]

    def details(self, ref):
        target = self.target(ref)
        return DetailsSnapshot(ref, target.title, target.facts, target.revision) if target else None

    def apply(self, target: TargetSnapshot, action: ActionSpec) -> OperationResult:
        raise NotImplementedError

    def execute(self, request: OperationRequest):
        previous = self._results.get(request.request_id)
        if previous:
            return previous[1] if previous[0] == request else OperationResult(ResultKind.ERROR, "Request ID already used.")
        target, actions = self.inspect_target(request.target)
        action = next((a for a in actions if a.enabled and a.action_id == request.action_id
                       and a.parameters == request.parameters), None)
        if (not target or target.availability != Availability.AVAILABLE
                or target.revision != request.expected_revision or not action):
            result = OperationResult(ResultKind.UNAVAILABLE, "State changed. Refresh and choose again.")
        else:
            try:
                result = self.apply(target, action)
            except Unavailable as error:
                result = OperationResult(ResultKind.ERROR, str(error))
        self._results[request.request_id] = (request, result)
        if len(self._results) > 128:
            self._results.pop(next(iter(self._results)))
        return result

    def provide_secret(self, pending, secret_stream):
        return OperationResult(ResultKind.ERROR, "No credentials requested.")

    def respond_confirmation(self, pending, accepted):
        return OperationResult(ResultKind.ERROR, "No native confirmation requested.")

    def refresh(self, pending):
        return OperationResult(ResultKind.ERROR, "No request in progress.")

    def cancel(self, pending):
        return OperationResult(ResultKind.ERROR, "No request in progress.")

    def close(self):
        self._results.clear()
