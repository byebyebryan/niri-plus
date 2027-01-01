"""BlueZ device controls with owned bus, request and discovery lifetimes."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import hashlib
import json
import re
import threading
import time
from typing import Callable
import unicodedata

from .model import (
    ActionKind, ActionSpec, Availability, DetailFact, DetailsSnapshot,
    InventorySnapshot, OperationRequest, OperationResult, PendingRef, ResultKind,
    TargetRef, TargetSnapshot, Utility,
)


ADAPTER = "org.bluez.Adapter1"
DEVICE = "org.bluez.Device1"
BATTERY = "org.bluez.Battery1"
PAIR_SECONDS = 120
CONNECTION_SECONDS = 25


class BluetoothError(RuntimeError):
    pass


def _name_key(title: str) -> str:
    """Compare visible names only for ambiguity, never for device identity."""
    text = unicodedata.normalize("NFKC", title).casefold()
    return " ".join("".join(" " if unicodedata.category(c).startswith("C") else c for c in text).split())


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class BluezBus:
    """Private client connection; NO_AUTO_START and unique-owner addressing."""

    def __init__(self, connection=None):
        from gi.repository import Gio, GLib
        self.Gio, self.GLib = Gio, GLib
        self.connection = connection
        self.context = GLib.MainContext.new()
        self._calls = {}

    def _connection(self):
        if self.connection is None:
            address = self.Gio.dbus_address_get_for_bus_sync(self.Gio.BusType.SYSTEM, None)
            self.connection = self.Gio.DBusConnection.new_for_address_sync(
                address, self.Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | self.Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None, None,
            )
        return self.connection

    def owner(self):
        try:
            result = self._connection().call_sync(
                "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetNameOwner",
                self.GLib.Variant("(s)", ("org.bluez",)), self.GLib.VariantType.new("(s)"),
                self.Gio.DBusCallFlags.NO_AUTO_START, 3000, None,
            )
            return result.unpack()[0]
        except Exception as error:
            raise BluetoothError("Bluetooth service unavailable; it was not started by this menu") from error

    def call(self, owner, path, interface, method, signature="()", values=()):
        try:
            result = self._connection().call_sync(
                owner, path, interface, method, self.GLib.Variant(signature, values), None,
                self.Gio.DBusCallFlags.NO_AUTO_START, 3000, None,
            )
            return result.unpack() if result else ()
        except Exception as error:
            name = getattr(error, "message", "Bluetooth request failed")
            # BlueZ method errors contain no PIN data; never serialize arguments.
            raise BluetoothError(str(name)[:512]) from error

    def objects(self):
        self.pump()
        owner = self.owner()
        objects = self.call(owner, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")[0]
        if owner != self.owner():
            raise BluetoothError("Bluetooth service changed during refresh")
        return owner, objects

    def set_power(self, owner, path, desired):
        return self.call(owner, path, "org.freedesktop.DBus.Properties", "Set", "(ssv)",
                         (ADAPTER, "Powered", self.GLib.Variant("b", desired)))

    def set_trust(self, owner, path, desired):
        return self.call(owner, path, "org.freedesktop.DBus.Properties", "Set", "(ssv)",
                         (DEVICE, "Trusted", self.GLib.Variant("b", desired)))

    def pairing_agent(self, owner, path):
        from .bt_agent import PairingAgent
        agent = PairingAgent(self, owner, path)
        agent.register()
        return agent

    def watch_advertisements(self, owner, paths):
        """Observe new advertising data for devices already cached by BlueZ."""
        def changed(_connection, sender, path, _interface, _signal, parameters):
            if sender != owner:
                return
            _device, changes, _invalidated = parameters.unpack()
            if changes.keys() & {"RSSI", "TxPower", "ManufacturerData", "ServiceData", "AdvertisingData"}:
                paths.add(path)

        connection = self._connection()
        self.context.push_thread_default()
        try:
            subscription = connection.signal_subscribe(
                owner, "org.freedesktop.DBus.Properties", "PropertiesChanged", None, DEVICE,
                self.Gio.DBusSignalFlags.NONE, changed,
            )
        finally:
            self.context.pop_thread_default()
        return lambda: connection.signal_unsubscribe(subscription)

    def start(self, owner, path, interface, method):
        pending = {"done": False, "error": None, "cancellable": self.Gio.Cancellable()}
        self._calls[id(pending)] = pending

        def finished(connection, result, unused):
            try:
                connection.call_finish(result)
            except Exception as error:
                pending["error"] = str(getattr(error, "message", "Bluetooth request failed"))[:512]
            pending["done"] = True
            self._calls.pop(id(pending), None)

        self.context.push_thread_default()
        try:
            self._connection().call(owner, path, interface, method, None, None,
                                    self.Gio.DBusCallFlags.NO_AUTO_START,
                                    1000 * (PAIR_SECONDS if method == "Pair" else CONNECTION_SECONDS),
                                    pending["cancellable"], finished, None)
        finally:
            self.context.pop_thread_default()
        return pending

    def pump(self):
        for _ in range(128):
            if not self.context.pending():
                break
            self.context.iteration(False)

    def stop_waiting(self, pending):
        pending["cancellable"].cancel()

    def close(self):
        for pending in list(self._calls.values()):
            pending["cancellable"].cancel()
        self.pump()
        if self.connection is not None:
            self.connection.close_sync(None)
            self.connection = None


@dataclass
class _Record:
    target: TargetSnapshot
    owner: str
    path: str
    adapter_path: str
    properties: dict
    adapter_address: str = ""


@dataclass
class _Pending:
    ref: PendingRef
    owner: str
    path: str
    native: object
    desired: bool
    deadline: float
    kind: str = "connection"
    agent: object = None
    presented_challenge: object = None


@dataclass
class _Discovery:
    pending: PendingRef
    adapter: _Record
    deadline: float
    baseline: set[TargetRef]
    advertised: set[str]
    stop_watching: Callable[[], None]
    timer: threading.Timer


@dataclass
class _Sighting:
    adapter: TargetRef
    path: str
    target: TargetSnapshot


class BluetoothBackend:
    def __init__(self, *, peer=None, clock=time.monotonic, scan_seconds=20):
        self.peer = peer or BluezBus()
        self.clock = clock
        self.scan_seconds = min(30, max(1, scan_seconds))
        self._records = {}
        self._pending = {}
        self._results = {}
        self._generation = 0
        self._discoveries: dict[TargetRef, _Discovery] = {}
        self._finished_scans: dict[TargetRef, tuple[PendingRef, OperationResult]] = {}
        self._known_devices: set[TargetRef] = set()
        self._seen: dict[TargetRef, _Sighting] = {}
        self._lock = threading.RLock()
        self._closed = False

    def _observe(self):
        with self._lock:
            owner, objects = self.peer.objects()
            if not isinstance(objects, dict) or len(objects) > 4096:
                raise BluetoothError("Bluetooth inventory is invalid")
            adapters = {path: interfaces[ADAPTER] for path, interfaces in objects.items() if ADAPTER in interfaces}
            records = {}
            adapter_refs = {}
            devices = set()
            for path, properties in adapters.items():
                identity = [owner, path, properties.get("Address")]
                ref = TargetRef("bluetooth-adapter", _digest(identity))
                adapter_refs[path] = ref
                powered = properties.get("Powered")
                # BlueZ can resolve a different address on the same path.
                # Bind power-off to the devices and names the user reviewed.
                affected = {
                    device_path: (device.get("Address"), device.get("AddressType"),
                                  str(device.get("Alias") or device.get("Address") or "Device"))
                    for device_path, interfaces in objects.items()
                    if (device := interfaces.get(DEVICE)) and device.get("Adapter") == path
                    and device.get("Connected") is True
                }
                connected = sorted(name for _, _, name in affected.values()) if powered is True else []
                title = str(properties.get("Alias") or properties.get("Name") or path.rsplit("/", 1)[-1])
                impact = _digest([identity, affected])
                state = {"powered": powered if type(powered) is bool else None, "adapter": path.rsplit("/", 1)[-1],
                         "connected_devices": (", ".join(connected) or ("None" if type(powered) is bool else "Unknown"))[:512],
                         "impact": impact,
                         "scanning_owned": ref in self._discoveries}
                power_label = "Powered on" if powered is True else "Powered off" if powered is False else "Power unknown"
                summary = f"{state['adapter']} · {power_label}"
                if powered is True:
                    summary += f" · {len(connected)} connected"
                elif powered is False:
                    summary += " · Power controls"
                target = TargetSnapshot(ref, title[:4096], summary, Availability.AVAILABLE if type(powered) is bool else Availability.UNKNOWN,
                                        _digest([identity, state]), status="Adapter", state=state,
                                        filter_terms=(state["adapter"], "adapter", "power"), facts=(
                                            DetailFact("Adapter", path), DetailFact("Address", str(properties.get("Address") or "Unknown")),
                                            DetailFact("Connected devices", state["connected_devices"]),
                                        ))
                records[ref] = _Record(target, owner, path, path, properties)
            for path, interfaces in objects.items():
                properties = interfaces.get(DEVICE)
                if not isinstance(properties, dict):
                    continue
                adapter_path = properties.get("Adapter")
                if adapter_path not in adapters:
                    continue
                adapter_ref = adapter_refs[adapter_path]
                identity = [adapter_ref.stable_id, path, properties.get("Address"), properties.get("AddressType")]
                ref = TargetRef("bluetooth-device", _digest(identity))
                devices.add(ref)
                paired, connected, trusted = (properties.get(key) if type(properties.get(key)) is bool else None for key in ("Paired", "Connected", "Trusted"))
                powered = adapters[adapter_path].get("Powered")
                if powered is not True:
                    if paired is False:
                        continue
                    connected = False if powered is False else None
                if paired is False and connected is False:
                    scan = self._discoveries.get(adapter_ref)
                    sighting = self._seen.get(ref)
                    fresh = scan and (ref not in scan.baseline or path in scan.advertised)
                    if not fresh and (not sighting or sighting.adapter != adapter_ref):
                        continue
                raw_battery = interfaces.get(BATTERY, {}).get("Percentage")
                battery = int(raw_battery) if connected and type(raw_battery) is int and 0 <= raw_battery <= 100 else None
                title = str(properties.get("Alias") or properties.get("Name") or properties.get("Address") or "Bluetooth device")
                pairing = "Paired" if paired is True else "Not paired" if paired is False else "Pairing state unknown"
                status = "Connected" if connected is True else pairing
                if connected is True:
                    summary = pairing + (f" · {battery}% battery" if battery is not None else " · Battery unknown")
                elif connected is False:
                    summary = "Found in search" if paired is False else "Disconnected"
                    if paired is True and trusted is True:
                        summary += " · Trusted"
                else:
                    summary = "Connection state unknown"
                address = str(properties.get("Address") or "Unknown")
                if powered is False:
                    summary = f"Adapter off · {adapter_path.rsplit('/', 1)[-1]}"
                elif powered is not True:
                    summary = f"Adapter power unknown · {adapter_path.rsplit('/', 1)[-1]}"
                elif len(adapters) > 1:
                    summary += f" · {adapter_path.rsplit('/', 1)[-1]}"
                state = {"connected": connected, "paired": paired, "trusted": trusted, "address": address,
                         "unique_name": bool(_name_key(title)),
                         "battery_percent": battery, "adapter": adapter_path.rsplit("/", 1)[-1], "powered": powered}
                facts = (
                    DetailFact("Address", address),
                    DetailFact("Adapter", state["adapter"]), DetailFact("Connection", "Connected" if connected is True else "Disconnected" if connected is False else "Unknown"),
                    DetailFact("Pairing", "Paired" if paired is True else "Not paired" if paired is False else "Unknown"),
                    DetailFact("Trust", "Trusted" if trusted is True else "Not trusted" if trusted is False else "Unknown"),
                    DetailFact("Battery", f"{battery}%" if battery is not None else "Unknown"),
                )
                target = TargetSnapshot(ref, title[:4096], summary,
                                        Availability.UNKNOWN if any(value is None for value in (powered, paired, connected, trusted)) else Availability.AVAILABLE if powered else Availability.UNAVAILABLE,
                                        _digest([identity, title, state]), status=status, active=connected is True,
                                        filter_terms=(state["adapter"], address, "unpaired" if paired is False else pairing),
                                        state=state, facts=facts)
                records[ref] = _Record(target, owner, path, adapter_path, properties,
                                       str(adapters[adapter_path].get("Address") or ""))
                if paired is False and connected is False:
                    self._seen[ref] = _Sighting(adapter_ref, path, target)
                else:
                    self._seen.pop(ref, None)
            self._known_devices = devices
            self._records = records
            visible = [record.target for record in records.values()]
            for ref, sighting in tuple(self._seen.items()):
                adapter = records.get(sighting.adapter)
                # Pairing can resolve an LE address on the same BlueZ path.
                if not adapter or not adapter.target.state["powered"] or (ref not in records and sighting.path in objects):
                    self._seen.pop(ref)
                elif ref not in records:
                    # Retain the observation for the user, never as a live
                    # BlueZ record that could authorize pairing or trust.
                    last = sighting.target
                    name = str(last.state["adapter"])
                    visible.append(TargetSnapshot(
                        ref, last.title, f"Last seen on {name} · Use Find devices to search again",
                        Availability.UNAVAILABLE, _digest([last.revision, "absent"]), status="Unavailable",
                        filter_terms=(name, "last seen"), state={"adapter": name, "address": last.state["address"]},
                        facts=tuple(f for f in last.facts if f.label in {"Address", "Adapter"}),
                    ))
            names = Counter(_name_key(t.title) for t in visible)
            for index, target in enumerate(visible):
                if names[_name_key(target.title)] > 1:
                    adapter = str(target.state["adapter"])
                    suffix = str(target.state.get("address") or adapter)
                    if len(adapters) > 1 and suffix != adapter:
                        suffix += f" · {adapter}"
                    visible[index] = replace(target, title=f"{target.title[:128]} · {suffix}",
                                             state={**target.state, "unique_name": False},
                                             revision=_digest([target.revision, "ambiguous", suffix]))
                    if target.ref in records:
                        records[target.ref].target = visible[index]
            # A fresh Rofi process starts on row zero. Keep discoveries at the
            # top until the next search or pairing, even with many saved devices.
            targets = tuple(sorted(visible, key=lambda t: (
                t.ref not in self._seen, t.ref not in records, not t.active,
                not (t.ref.kind == "bluetooth-adapter" and t.state["powered"] is not True),
                t.availability != Availability.AVAILABLE, t.ref.kind == "bluetooth-adapter",
                t.title.casefold(), t.ref.stable_id)))
            states = [t.state for t in targets if t.ref.kind == "bluetooth-adapter"]
            powered = [s["adapter"] for s in states if s["powered"] is True]
            if not states:
                notice = "No Bluetooth adapter"
            elif powered:
                notice = f"Bluetooth on · {', '.join(powered)} · {sum(t.active for t in targets)} connected"
            elif any(s["powered"] is None for s in states):
                notice = "Bluetooth power unknown · Alt+R to refresh"
            else:
                notice = "Bluetooth off · Open an adapter to turn it on"
            return InventorySnapshot(Utility.BLUETOOTH, _digest([t.revision for t in targets]), datetime.now(timezone.utc).isoformat(), targets,
                                     notice[:1024])

    def snapshot(self, utility=Utility.BLUETOOTH):
        if utility != Utility.BLUETOOTH:
            return InventorySnapshot(Utility.BLUETOOTH, "unavailable", datetime.now(timezone.utc).isoformat(), (), "This adapter owns Bluetooth only")
        try:
            return self._observe()
        except Exception as error:
            self._records = {}
            return InventorySnapshot(Utility.BLUETOOTH, "unavailable", datetime.now(timezone.utc).isoformat(), (), str(error)[:1024] or "Bluetooth unavailable")

    def _record(self, ref):
        self._observe()
        if ref not in self._records:
            raise BluetoothError("Bluetooth device or service changed; refresh and select the current target")
        return self._records[ref]

    def target(self, ref):
        try:
            return self._observe().find(ref)
        except Exception:
            return None

    def details(self, ref):
        target = self.target(ref)
        return DetailsSnapshot(ref, target.title, target.facts, target.revision) if target else None

    def actions(self, ref):
        return self.inspect_target(ref)[1]

    def inspect_target(self, ref):
        target = self.target(ref)
        if not target or target.availability != Availability.AVAILABLE:
            return target, ()
        state = target.state
        if ref.kind == "bluetooth-adapter":
            desired = not bool(state["powered"])
            actions = [ActionSpec("set-adapter-power", "Turn Bluetooth on" if desired else "Turn Bluetooth off",
                                  ActionKind.OPERATION if desired else ActionKind.CONFIRM,
                                  {"desired_on": desired, "impact": state["impact"]},
                                  confirmation="" if desired else f"Turn off {state['adapter']}? Connected devices: {state['connected_devices']}. Pairings stay.")]
            if state["powered"]:
                actions.append(ActionSpec("start-discovery", "Find devices", ActionKind.OPERATION))
            return target, tuple(actions)
        actions = []
        if state["connected"] or state["paired"]:
            desired = not state["connected"]
            actions.append(ActionSpec("set-device-connection", "Connect" if desired else "Disconnect",
                               ActionKind.OPERATION if desired else ActionKind.CONFIRM,
                               {"desired_connected": desired, "device_revision": target.revision},
                               confirmation="" if desired else f"Disconnect {target.title[:160]} on {state['adapter']}? Pairing and trust stay."))
        if state["paired"] is False:
            actions.append(ActionSpec("pair-device", "Pair", ActionKind.CONFIRM,
                                      confirmation=f"Pair {target.title[:160]} on {state['adapter']}? Check its address in Details. Pairing may connect it. Trust stays unchanged."))
        elif state["paired"] is True:
            desired = not state["trusted"]
            actions.append(ActionSpec("set-device-trust", "Trust device" if desired else "Stop trusting device", ActionKind.CONFIRM,
                                      {"desired_trusted": desired},
                                      confirmation=f"{'Trust' if desired else 'Stop trusting'} {target.title[:160]} on {state['adapter']}? Trust permits future connections without asking. Pairing and connection stay unchanged."))
            record = self._records.get(ref)
            forget = self._forget_action(record) if record and record.target == target else None
            if forget:
                actions.append(forget)
        return target, tuple(actions)

    def _forget_action(self, record: _Record) -> ActionSpec | None:
        target = record.target
        state = target.state
        address = state.get("address")
        if (target.ref.kind != "bluetooth-device" or target.availability != Availability.AVAILABLE
                or state.get("powered") is not True or state.get("paired") is not True
                or record.properties.get("AddressType") not in {"public", "random"}
                or not record.path.startswith(record.adapter_path + "/")
                or not all(re.fullmatch(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}", value or "")
                           for value in (record.adapter_address, address))):
            return None
        reason = ""
        if state["connected"] is not False:
            reason = "Disconnect this device first"
        elif any(p.owner == record.owner and p.path == record.path for p in self._pending.values()):
            reason = "Wait for the current Bluetooth request to finish"
        return ActionSpec(
            "forget-device", "Forget device", ActionKind.CONFIRM,
            {"device_address": address, "adapter_address": record.adapter_address},
            "Remove this pairing from this adapter? You’ll need to pair again to reconnect.",
            enabled=not reason, disabled_reason=reason,
        )

    def _forget_device(self, record: _Record, request: OperationRequest) -> OperationResult:
        action = self._forget_action(record)
        if (not action or not action.enabled or request.expected_revision != record.target.revision
                or request.parameters != action.parameters):
            raise BluetoothError("Device changed. Review the pairing and connection again.")
        uncertain = OperationResult(ResultKind.ERROR, "Could not verify pairing removal. Refresh Bluetooth.")
        try:
            reply = self.peer.call(record.owner, record.adapter_path, ADAPTER, "RemoveDevice", "(o)", (record.path,))
            owner, objects = self.peer.objects()
            adapter = objects.get(record.adapter_path, {}).get(ADAPTER, {})
            if (reply != () or owner != record.owner or len(objects) > 4096 or adapter.get("Powered") is not True
                    or adapter.get("Address") != record.adapter_address):
                return uncertain
            # A nearby device can reappear immediately as an unpaired
            # discovery. A lost adapter or an unknown pairing is not proof.
            for path, interfaces in objects.items():
                device = interfaces.get(DEVICE)
                if path == record.path and (not device or device.get("Adapter") != record.adapter_path
                                            or device.get("Address") != action.parameters["device_address"]):
                    return uncertain
                if (device and device.get("Adapter") == record.adapter_path
                        and str(device.get("Address")).upper() == action.parameters["device_address"].upper()
                        and (device.get("Paired") is not False or device.get("Connected") is not False)):
                    return uncertain
        except Exception:
            return uncertain
        self._seen.pop(request.target, None)
        return OperationResult(ResultKind.COMPLETE, f"Forgot ‘{record.target.title[:160]}’. Pair again to reconnect.")

    def _start_discovery(self, record, request):
        ref = record.target.ref
        with self._lock:
            scan = self._discoveries.get(ref)
            if scan is None:
                self._generation += 1
                pending = PendingRef(request.request_id, ref, self._generation)
                timer = threading.Timer(self.scan_seconds, self._stop_discovery, args=(ref, pending))
                timer.daemon = True
                advertised = set()
                stop_watching = self.peer.watch_advertisements(record.owner, advertised)
                try:
                    self.peer.call(record.owner, record.path, ADAPTER, "StartDiscovery")
                except Exception:
                    stop_watching()
                    raise
                self._seen = {r: sighting for r, sighting in self._seen.items() if sighting.adapter != ref}
                self._finished_scans.pop(ref, None)
                scan = _Discovery(pending, record, self.clock() + self.scan_seconds,
                                  self._known_devices, advertised, stop_watching, timer)
                self._discoveries[ref] = scan
                try:
                    timer.start()
                except Exception:
                    self._stop_discovery(ref, pending, collect=False)
                    raise
            return self._scan_progress(scan, record.target)

    def _scan_progress(self, scan, adapter):
        count = sum(item.adapter == adapter.ref for item in self._seen.values())
        remaining = max(0, round(scan.deadline - self.clock()))
        return OperationResult(ResultKind.PENDING,
                               f"Searching on {adapter.state['adapter']} · {count} found · {remaining}s left",
                               adapter, scan.pending)

    def _stop_discovery(self, ref, pending=None, *, collect=True):
        """The timer and Show results race. Only the matching scan may release its lease."""
        with self._lock:
            scan = self._discoveries.get(ref)
            if scan is None or (pending is not None and scan.pending != pending):
                return
            scan.timer.cancel()
            try:
                if collect:
                    # One final read while we still own discovery, even if the
                    # user never interacted with the progress view.
                    inventory = self._observe()
                    adapter = inventory.find(ref)
                    if not adapter or adapter.state.get("powered") is not True:
                        raise BluetoothError("Bluetooth adapter changed during discovery")
                    found = [item for item in inventory.targets if item.ref in self._seen and self._seen[item.ref].adapter == ref]
                    message = (f"Search complete · {len(found)} found on {adapter.state['adapter']}" if found
                               else "No new devices found. Check pairing mode and try Find devices again.")
                    result = OperationResult(ResultKind.COMPLETE, message, found[0] if found else adapter)
            except Exception:
                result = OperationResult(ResultKind.ERROR, "Bluetooth discovery could not read the adapter. Refresh to retry.")
            finally:
                self._discoveries.pop(ref)
                try:
                    scan.stop_watching()
                except Exception:
                    result = OperationResult(ResultKind.ERROR, "Could not end Bluetooth observation. Close the menu to release this client.")
                try:
                    if self.peer.owner() == scan.adapter.owner:
                        self.peer.call(scan.adapter.owner, scan.adapter.path, ADAPTER, "StopDiscovery")
                except Exception:
                    result = OperationResult(ResultKind.ERROR, "Could not confirm discovery stopped. Close to release this client.")
            if collect:
                self._finished_scans[ref] = (scan.pending, result)

    def _refresh_discovery(self, pending, *, finish=False):
        with self._lock:
            scan = self._discoveries.get(pending.target)
            if scan and scan.pending == pending:
                if not finish and self.clock() < scan.deadline:
                    target = self.target(pending.target)
                    if target and target.state.get("powered") is True:
                        return self._scan_progress(scan, target)
                self._stop_discovery(pending.target, pending)
            finished = self._finished_scans.get(pending.target)
            if finished and finished[0] == pending:
                return finished[1]
            return OperationResult(ResultKind.ERROR, "No matching owned Bluetooth discovery")

    def execute(self, request: OperationRequest):
        if self._closed:
            return OperationResult(ResultKind.UNAVAILABLE, "Bluetooth controls are closed")
        signature = _digest([request.invocation_id, request.target.to_json(), request.action_id,
                             request.expected_revision, dict(request.parameters)])
        previous = self._results.get(request.request_id)
        if previous:
            return previous[1] if previous[0] == signature else OperationResult(ResultKind.ERROR, "Request identity was reused for another operation")
        try:
            record = self._record(request.target)
            state = record.target.state
            if request.action_id == "forget-device":
                result = self._forget_device(record, request)
            elif request.action_id == "set-adapter-power" and request.target.kind == "bluetooth-adapter":
                desired = request.parameters.get("desired_on")
                if type(desired) is not bool or type(state["powered"]) is not bool:
                    raise BluetoothError("Bluetooth power requires an explicit desired state")
                if not desired and request.parameters.get("impact") != state["impact"]:
                    raise BluetoothError("Connected devices changed; review the updated power-off confirmation")
                self.peer.set_power(record.owner, record.path, desired)
                observed = self._record(request.target).target
                if observed.state["powered"] is not desired:
                    raise BluetoothError("Power state is not yet confirmed; refresh. Hardware blocks remain owned by the system.")
                result = OperationResult(ResultKind.COMPLETE, observed.summary, observed)
            elif request.action_id == "start-discovery" and request.target.kind == "bluetooth-adapter":
                if state["powered"] is not True:
                    raise BluetoothError("Turn on the adapter before discovery")
                result = self._start_discovery(record, request)
            elif request.action_id == "set-device-connection" and request.target.kind == "bluetooth-device":
                desired = request.parameters.get("desired_connected")
                if type(desired) is not bool or state["powered"] is not True or type(state["connected"]) is not bool or type(state["paired"]) is not bool:
                    raise BluetoothError("Connection requires an explicit intent and a powered adapter")
                if state["connected"] == desired:
                    result = OperationResult(ResultKind.COMPLETE, record.target.summary, record.target)
                else:
                    if request.expected_revision != record.target.revision:
                        raise BluetoothError("Device changed. Review its connection options again.")
                    if desired and not state["paired"]:
                        raise BluetoothError("Pair the device before connecting")
                    self._generation += 1
                    pending = PendingRef(request.request_id, request.target, self._generation)
                    native = self.peer.start(record.owner, record.path, DEVICE, "Connect" if desired else "Disconnect")
                    self._pending[pending] = _Pending(pending, record.owner, record.path, native, desired, self.clock() + CONNECTION_SECONDS)
                    result = OperationResult(ResultKind.PENDING, "Connecting" if desired else "Disconnecting", record.target, pending)
            elif request.action_id == "pair-device" and request.target.kind == "bluetooth-device":
                if state["powered"] is not True or state["paired"] is not False:
                    raise BluetoothError("Pairing requires a freshly discovered unpaired device on a powered adapter")
                if request.expected_revision != record.target.revision:
                    raise BluetoothError("Device changed. Review the pairing confirmation again.")
                if any(entry.kind == "pairing" for entry in self._pending.values()):
                    raise BluetoothError("Another owned pairing is still pending")
                agent = self.peer.pairing_agent(record.owner, record.path)
                try:
                    native = self.peer.start(record.owner, record.path, DEVICE, "Pair")
                except Exception:
                    agent.close()
                    raise
                self._generation += 1
                pending = PendingRef(request.request_id, request.target, self._generation)
                self._pending[pending] = _Pending(pending, record.owner, record.path, native, True,
                                                  self.clock() + PAIR_SECONDS, "pairing", agent)
                result = OperationResult(ResultKind.PENDING, "Pairing with the selected device. Trust is unchanged.", record.target, pending)
            elif request.action_id == "set-device-trust" and request.target.kind == "bluetooth-device":
                desired = request.parameters.get("desired_trusted")
                if type(desired) is not bool or state["paired"] is not True:
                    raise BluetoothError("Trust requires an explicit choice for a paired device")
                if request.expected_revision != record.target.revision:
                    raise BluetoothError("Device state changed; review the trust confirmation again")
                self.peer.set_trust(record.owner, record.path, desired)
                observed = self._record(request.target).target
                if observed.state["trusted"] is not desired:
                    raise BluetoothError("Trust state is not yet confirmed; refresh")
                result = OperationResult(ResultKind.COMPLETE, "Observed the requested trust state. Pairing and connection were not changed.", observed)
            else:
                raise BluetoothError("Unsupported Bluetooth action")
        except Exception as error:
            result = OperationResult(ResultKind.ERROR, str(error)[:1024] or "Bluetooth request failed")
        self._results[request.request_id] = (signature, result)
        if len(self._results) > 128:
            self._results.pop(next(iter(self._results)))
        return result

    def refresh(self, pending):
        if pending.target.kind == "bluetooth-adapter":
            return self._refresh_discovery(pending)
        entry = self._pending.get(pending)
        if entry is None:
            return OperationResult(ResultKind.ERROR, "No matching owned Bluetooth request")
        try:
            try:
                record = self._record(pending.target)
            except BluetoothError:
                # LE pairing may resolve a random address to its identity
                # address. Only a successful reply to this exact owned Pair
                # call can establish that transition on the same native path.
                record = next((item for item in self._records.values()
                               if entry.kind == "pairing" and entry.native.get("done")
                               and not entry.native.get("error") and item.owner == entry.owner
                               and item.path == entry.path and item.target.state.get("paired") is True), None)
                if record is None:
                    raise
            if record.owner != entry.owner or record.path != entry.path:
                raise BluetoothError("Bluetooth target changed while waiting")
            if entry.agent and entry.agent.error:
                raise BluetoothError(entry.agent.error)
            expired = self.clock() >= entry.deadline
            observed = record.target.state["paired" if entry.kind == "pairing" else "connected"]
            replied = entry.native.get("done") and not entry.native.get("error")
            if observed == entry.desired and (replied or expired):
                self._finish_pending(pending, entry)
                status = "Paired" if entry.kind == "pairing" else "Connected" if observed else "Disconnected"
                return OperationResult(ResultKind.COMPLETE, f"{record.target.title[:160]} · {status}", record.target)
            if entry.native.get("done") and entry.native.get("error"):
                raise BluetoothError(str(entry.native["error"]))
            if expired:
                self._finish_pending(pending, entry, cancel_pairing=True)
                return OperationResult(ResultKind.ERROR, "Bluetooth status unknown after the bounded wait; refresh", record.target)
            if entry.agent and entry.agent.challenge:
                entry.presented_challenge = entry.agent.challenge
                method, _invocation, prompt = entry.agent.challenge
                if method in {"RequestPinCode", "RequestPasskey"}:
                    return OperationResult(ResultKind.NEEDS_SECRET, "Pairing input for the pinned Bluetooth device", record.target, pending, secret_prompt=prompt)
                return OperationResult(ResultKind.NEEDS_CONFIRMATION, "Confirm pairing with the pinned Bluetooth device", record.target, pending, confirmation_prompt=prompt)
            return OperationResult(ResultKind.PENDING, "Waiting for observed Bluetooth state", record.target, pending,
                                   display_prompt=entry.agent.display if entry.agent else "")
        except Exception as error:
            self._finish_pending(pending, entry)
            return OperationResult(ResultKind.ERROR, str(error)[:1024] or "Bluetooth request unavailable")

    def _finish_pending(self, pending, entry, *, cancel_pairing=False):
        self._pending.pop(pending, None)
        if cancel_pairing and entry.kind == "pairing" and not entry.native.get("done"):
            try:
                record = self._record(pending.target)
                if record.owner == entry.owner and record.path == entry.path and record.target.state["paired"] is False:
                    self.peer.call(entry.owner, entry.path, DEVICE, "CancelPairing")
            except Exception:
                pass
        if entry.agent:
            entry.agent.close()
        self.peer.stop_waiting(entry.native)

    def cancel(self, pending):
        if pending.target.kind == "bluetooth-adapter":
            return self._refresh_discovery(pending, finish=True)
        entry = self._pending.get(pending)
        if entry is None:
            return OperationResult(ResultKind.ERROR, "No matching owned Bluetooth request")
        self._finish_pending(pending, entry, cancel_pairing=True)
        if entry.kind == "pairing":
            return OperationResult(ResultKind.CANCELLED, "Stopped this owned pairing attempt. Refresh to observe the device; no pairing was removed and trust was not changed.")
        # BlueZ Connect has no NM-style per-activation handle. Cancelling the
        # client wait must not disconnect a connection another actor completed.
        return OperationResult(ResultKind.CANCELLED, "Stopped waiting. Bluetooth may still connect or disconnect; refresh to observe the result.")

    def provide_secret(self, pending, secret_stream):
        entry = self._pending.get(pending)
        try:
            if entry is None or entry.agent is None:
                raise BluetoothError("No matching owned pairing input")
            if self.clock() >= entry.deadline:
                raise BluetoothError("Pairing input expired")
            self._record(pending.target)
            if entry.agent.challenge is not entry.presented_challenge:
                raise BluetoothError("Pairing input changed before submission")
            entry.agent.provide_secret(secret_stream)
            return self.refresh(pending)
        except Exception:
            if entry:
                self._finish_pending(pending, entry, cancel_pairing=True)
            return OperationResult(ResultKind.ERROR, "Bluetooth pairing input was invalid or no longer requested")

    def respond_confirmation(self, pending, accepted):
        entry = self._pending.get(pending)
        try:
            if entry is None or entry.agent is None:
                raise BluetoothError("No matching owned pairing confirmation")
            if self.clock() >= entry.deadline:
                raise BluetoothError("Pairing confirmation expired")
            self._record(pending.target)
            if entry.agent.challenge is not entry.presented_challenge:
                raise BluetoothError("Pairing confirmation changed before submission")
            entry.agent.confirm(accepted)
            if not accepted:
                return self.cancel(pending)
            return self.refresh(pending)
        except Exception:
            if entry:
                self._finish_pending(pending, entry, cancel_pairing=True)
            return OperationResult(ResultKind.ERROR, "Bluetooth pairing confirmation is no longer available")

    def close(self):
        if self._closed:
            return
        self._closed = True
        for ref in list(self._discoveries):
            self._stop_discovery(ref, collect=False)
        self._finished_scans.clear()
        for pending, entry in list(self._pending.items()):
            self._finish_pending(pending, entry, cancel_pairing=True)
        self._pending.clear()
        self.peer.close()
