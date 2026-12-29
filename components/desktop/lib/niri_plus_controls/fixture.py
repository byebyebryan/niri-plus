"""Inert, stateful fixture backend used by unit and private-Xvfb proofs."""

from __future__ import annotations

from dataclasses import dataclass, field
import datetime as dt
import io
import uuid
from typing import BinaryIO, Sequence

from .model import (
    ActionKind,
    ActionSpec,
    Availability,
    ControlsBackend,
    DetailFact,
    DetailsSnapshot,
    InventorySnapshot,
    OperationRequest,
    OperationResult,
    PendingRef,
    ResultKind,
    TargetRef,
    TargetSnapshot,
    Utility,
)


@dataclass(slots=True)
class _Record:
    ref: TargetRef
    title: str
    kind: str
    state: dict[str, object]
    availability: Availability = Availability.AVAILABLE
    status: str = ""
    details: dict[str, str] = field(default_factory=dict)
    filter_terms: tuple[str, ...] = ()
    revision: int = 1


@dataclass(slots=True)
class _Pending:
    ref: PendingRef
    utility: Utility
    persistence: str
    secret_received: bool = False
    refresh_count: int = 0


class FixtureBackend(ControlsBackend):
    """A pure in-memory backend. It never contacts host services or devices."""

    def __init__(self, utility: Utility | str, *, complete_after_refresh: int = 1):
        self.utility = Utility(utility)
        self.complete_after_refresh = max(1, int(complete_after_refresh))
        self._records = self._seed(self.utility)
        self._pending: dict[str, _Pending] = {}
        self.events: list[dict[str, object]] = []
        self._closed = False

    @staticmethod
    def _seed(utility: Utility) -> dict[TargetRef, _Record]:
        if utility == Utility.NETWORK:
            records = (
                _Record(
                    TargetRef("connection", "nm:uuid:home-001"),
                    "Home",
                    "connection",
                    {"connected": True, "adapter": "wlan0", "security": "WPA2 Personal", "ssid": "Home"},
                    status="Connected",
                    details={"Adapter": "wlan0", "Security": "WPA2 Personal", "Profile": "Home"},
                    filter_terms=("wifi", "wlan0", "connected"),
                ),
                _Record(
                    TargetRef("access-point", "nm:ap:studio:wlan0:01"),
                    "Studio",
                    "access-point",
                    {"connected": False, "adapter": "wlan0", "security": "WPA3 Personal", "signal": 76, "saved": True},
                    status="Saved · Available",
                    details={"Adapter": "wlan0", "Security": "WPA3 Personal", "Signal": "76%", "Saved profile": "Studio"},
                    filter_terms=("wlan0", "wpa3", "saved", "76%"),
                ),
                _Record(
                    TargetRef("access-point", "nm:ap:studio:wlan1:02"),
                    "Studio",
                    "access-point",
                    {"connected": False, "adapter": "wlan1", "security": "WPA3 Personal", "signal": 42, "saved": False},
                    status="Available",
                    details={"Adapter": "wlan1", "Security": "WPA3 Personal", "Signal": "42%"},
                    filter_terms=("wlan1", "wpa3", "42%"),
                ),
                _Record(
                    TargetRef("wifi-profile", "nm:uuid:guest-unavailable"),
                    "Guest",
                    "profile",
                    {"connected": False, "adapter": "wlan0", "security": "Open", "saved": True,
                     "uuid": "fe8f64ea-6b84-414d-a884-a05813c7d078"},
                    Availability.UNAVAILABLE,
                    status="Saved · Adapter unavailable",
                    details={"Adapter": "wlan0", "Security": "Open", "Profile": "Guest", "Availability": "Unavailable"},
                    filter_terms=("saved", "unavailable"),
                ),
                _Record(
                    TargetRef("radio", "nm:radio:wifi"),
                    "Wi-Fi radio",
                    "radio",
                    {"powered": True, "scope": "global", "affected": "wlan0, wlan1"},
                    status="Global Wi-Fi on",
                    details={"Scope": "Global Wi-Fi radio", "Affected interfaces": "wlan0, wlan1", "Ethernet": "Unaffected"},
                    filter_terms=("radio", "global", "wifi", "wlan0", "wlan1"),
                ),
                _Record(
                    TargetRef("device", "fixture:network:cjk-01"),
                    "路由器 <Lab & Work> — Example Long Adapter Label 0123456789 ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                    "device",
                    {"connected": False, "adapter": "wlan-extra-long-device-name", "security": "WPA3 Personal", "signal": 63},
                    status="Available",
                    details={"Adapter": "wlan-extra-long-device-name", "Security": "WPA3 Personal", "Signal": "63%"},
                    filter_terms=("cjk", "long label", "wlan-extra-long-device-name"),
                ),
            )
        elif utility == Utility.AUDIO:
            records = (
                _Record(
                    TargetRef("audio-output", "pw:device:usb-speakers:71"),
                    "USB speakers",
                    "audio-output",
                    {"direction": "output", "volume_percent": 45, "muted": False, "is_default": True, "available": True},
                    status="Default output · 45% · Unmuted",
                    details={"Direction": "Output", "Volume": "45%", "Mute": "Unmuted", "Default": "Yes"},
                    filter_terms=("output", "default", "usb"),
                ),
                _Record(
                    TargetRef("audio-output", "pw:device:headphones:72"),
                    "Headphones",
                    "audio-output",
                    {"direction": "output", "volume_percent": 30, "muted": False, "is_default": False, "available": True},
                    status="Output · 30% · Unmuted",
                    details={"Direction": "Output", "Volume": "30%", "Mute": "Unmuted", "Default": "No"},
                    filter_terms=("output", "headset"),
                ),
                _Record(
                    TargetRef("audio-input", "pw:device:usb-microphone:73"),
                    "USB microphone",
                    "audio-input",
                    {"direction": "input", "volume_percent": 65, "muted": True, "is_default": True, "available": True},
                    status="Default input · 65% · Muted",
                    details={"Direction": "Input", "Volume": "65%", "Mute": "Muted", "Default": "Yes"},
                    filter_terms=("input", "microphone", "default"),
                ),
                _Record(
                    TargetRef("audio-output", "pw:device:hdmi:74"),
                    "HDMI / DisplayPort",
                    "audio-output",
                    {"direction": "output", "volume_percent": None, "muted": False, "is_default": False, "available": False},
                    Availability.UNAVAILABLE,
                    status="Unavailable · Volume unknown",
                    details={"Direction": "Output", "Availability": "Unavailable", "Volume": "Unknown"},
                    filter_terms=("hdmi", "unavailable"),
                ),
                _Record(
                    TargetRef("audio-stream", "pw:stream:player:81"),
                    "Player · #81", "audio-stream",
                    {"direction": "playback", "volume_percent": 60, "muted": False,
                     "output": "pw:device:usb-speakers:71"},
                    details={"Application": "Player", "Output": "USB speakers", "Volume": "60%", "Mute": "Unmuted"},
                    filter_terms=("playback", "application", "stream"),
                ),
            )
        elif utility == Utility.BLUETOOTH:
            records = (
                _Record(
                    TargetRef("bluetooth-device", "bluez:/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF"),
                    "Headphones",
                    "bluetooth-device",
                    {"paired": True, "trusted": True, "connected": True, "battery_percent": None, "adapter": "hci0",
                     "powered": True, "address": "AA:BB:CC:DD:EE:FF", "unique_name": True},
                    status="Connected · Paired · Battery unknown",
                    details={"Adapter": "hci0", "Paired": "Yes", "Trusted": "Yes", "Connected": "Yes", "Battery": "Unknown"},
                    filter_terms=("paired", "connected", "hci0"),
                ),
                _Record(
                    TargetRef("bluetooth-device", "bluez:/org/bluez/hci0/dev_11_22_33_44_55_66"),
                    "BT speaker",
                    "bluetooth-device",
                    {"paired": True, "trusted": True, "connected": False, "battery_percent": None, "adapter": "hci0",
                     "powered": True, "address": "11:22:33:44:55:66", "unique_name": True},
                    status="Paired · Disconnected · Battery unknown",
                    details={"Adapter": "hci0", "Paired": "Yes", "Trusted": "Yes", "Connected": "No", "Battery": "Unknown"},
                    filter_terms=("paired", "disconnected", "hci0"),
                ),
                _Record(
                    TargetRef("bluetooth-adapter", "bluez:/org/bluez/hci0"),
                    "Bluetooth adapter hci0",
                    "bluetooth-adapter",
                    {"powered": True, "adapter": "hci0", "connected_devices": "Headphones"},
                    status="Powered on · 1 connected device",
                    details={"Adapter": "hci0", "Powered": "Yes", "Connected devices": "Headphones"},
                    filter_terms=("adapter", "power", "hci0"),
                ),
            )
        else:
            raise ValueError("Use the dedicated fixture for this control")
        return {record.ref: record for record in records}

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("fixture backend is closed")

    @staticmethod
    def _revision(record: _Record) -> str:
        return f"fixture-{record.revision}"

    def _summary(self, record: _Record) -> str:
        state = record.state
        if record.kind == "connection":
            return f"Wi-Fi · {state['adapter']} · {state['security']}"
        if record.kind in {"access-point", "device"}:
            saved = "Saved · " if state.get("saved") else ""
            suffix = "Connected" if state.get("connected") else f"{state['signal']}%"
            return f"{saved}{state['adapter']} · {state['security']} · {suffix}"
        if record.kind == "profile":
            return f"Saved profile · {state['adapter']} · {state['security']}"
        if record.kind == "radio":
            return "Global Wi-Fi radio · Ethernet unaffected"
        if record.kind.startswith("audio-"):
            direction = str(state["direction"]).title()
            volume = state.get("volume_percent")
            volume_label = "Volume unknown" if volume is None else f"{volume}%"
            mute = "Muted" if state.get("muted") else "Unmuted"
            default = "Default " + direction.lower() if state.get("is_default") else direction
            route = record.details.get("Output", default)
            return f"{route} · {volume_label} · {mute}"
        if record.kind == "bluetooth-device":
            connection = "Connected" if state.get("connected") else "Disconnected"
            paired = "Paired" if state.get("paired") else "Not paired"
            if not state.get("connected"):
                return f"{paired} · {connection}" + (" · Trusted" if state.get("trusted") else "")
            battery = state.get("battery_percent")
            battery_label = "Battery unknown" if battery is None else f"Battery {battery}%"
            return f"{paired} · {connection} · {battery_label}"
        if record.kind == "bluetooth-adapter":
            return "Powered on" if state.get("powered") else "Powered off"
        return record.status or "State unknown"

    def _status(self, record: _Record) -> str:
        if record.kind == "connection":
            return "Connected" if record.state.get("connected") else "Disconnected"
        if record.kind == "access-point":
            return "Connected" if record.state.get("connected") else record.status
        if record.kind == "radio":
            return "Global Wi-Fi on" if record.state.get("powered") else "Global Wi-Fi off"
        if record.kind == "audio-stream":
            return "Playback"
        if record.kind.startswith("audio-"):
            direction = str(record.state["direction"]).title()
            default = f"Default {direction.lower()} · " if record.state.get("is_default") else f"{direction} · "
            volume = record.state.get("volume_percent")
            volume_text = "Volume unknown" if volume is None else f"{volume}%"
            mute_text = "Muted" if record.state.get("muted") else "Unmuted"
            return default + volume_text + " · " + mute_text
        if record.kind == "bluetooth-device":
            return self._summary(record)
        if record.kind == "bluetooth-adapter":
            return self._summary(record)
        return record.status or "State unknown"

    def _snapshot_target(self, record: _Record) -> TargetSnapshot:
        facts = tuple(DetailFact(label, value) for label, value in record.details.items())
        return TargetSnapshot(
            ref=record.ref,
            title=record.title,
            summary=self._summary(record),
            availability=record.availability,
            revision=self._revision(record),
            status=self._status(record),
            active=bool(
                record.state.get("connected")
                or (record.kind.startswith("audio-") and record.state.get("is_default"))
            ),
            filter_terms=record.filter_terms,
            facts=facts,
            state=record.state.copy(),
        )

    def snapshot(self, utility: Utility) -> InventorySnapshot:
        self._ensure_open()
        if Utility(utility) != self.utility:
            raise ValueError("fixture backend utility mismatch")
        targets = tuple(self._snapshot_target(item) for item in self._records.values())
        return InventorySnapshot(
            utility=self.utility,
            revision="fixture-inventory-" + str(sum(item.revision for item in self._records.values())),
            observed_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            targets=targets,
        )

    def target(self, ref: TargetRef) -> TargetSnapshot | None:
        self._ensure_open()
        record = self._records.get(ref)
        return self._snapshot_target(record) if record else None

    def inspect_target(self, ref: TargetRef) -> tuple[TargetSnapshot | None, Sequence[ActionSpec]]:
        return self.target(ref), self.actions(ref)

    def details(self, ref: TargetRef) -> DetailsSnapshot | None:
        self._ensure_open()
        record = self._records.get(ref)
        if not record:
            return None
        facts = tuple(DetailFact(label, value) for label, value in record.details.items())
        if record.availability != Availability.AVAILABLE and not any(f.label == "Availability" for f in facts):
            facts += (DetailFact("Availability", "Unavailable"),)
        return DetailsSnapshot(ref, record.title, facts, self._revision(record))

    def actions(self, ref: TargetRef) -> Sequence[ActionSpec]:
        self._ensure_open()
        record = self._records.get(ref)
        if not record:
            return ()
        if record.kind == "profile" and record.state.get("uuid"):
            return (ActionSpec("forget-network", "Forget network", ActionKind.CONFIRM,
                               {"profile_uuid": record.state["uuid"]},
                               "Remove this saved profile for all adapters?",
                               enabled=record.state.get("connected") is False,
                               disabled_reason="Disconnect this profile on every adapter first"),)
        if record.availability != Availability.AVAILABLE:
            return ()
        if self.utility == Utility.NETWORK:
            if record.kind == "connection" and record.state.get("connected"):
                return (
                    ActionSpec(
                        "disconnect",
                        "Disconnect",
                        ActionKind.CONFIRM,
                        confirmation=f"Disconnect {record.title} on {record.state['adapter']}?",
                    ),
                )
            if record.kind == "radio":
                action_label = "Turn Wi-Fi off" if record.state.get("powered") else "Turn Wi-Fi on"
                return (
                    ActionSpec(
                        "set-wifi-radio",
                        action_label,
                        ActionKind.CONFIRM if record.state.get("powered") else ActionKind.OPERATION,
                        parameters={"desired_on": not bool(record.state.get("powered"))},
                        confirmation="Turn off the global Wi-Fi radio on wlan0 and wlan1? Ethernet remains enabled.",
                    ),
                )
            if record.kind in {"access-point", "device"}:
                return (
                    ActionSpec(
                        "connect",
                        "Connect",
                        ActionKind.OPERATION,
                    ),
                )
            return (
                ActionSpec("advanced-settings", "Advanced settings", ActionKind.OPERATION),
            )
        if self.utility == Utility.AUDIO:
            direction = str(record.state.get("direction", "output"))
            actions = []
            if record.kind == "audio-stream":
                for ref, output in self._records.items():
                    if (ref.kind == "audio-output" and ref.stable_id != record.state["output"]
                            and output.availability == Availability.AVAILABLE):
                        actions.append(ActionSpec("move-" + ref.stable_id, f"Move to {output.title}",
                                                  ActionKind.OPERATION, {"output": ref.stable_id},
                                                  description="Move only this stream · keep the default output", quick=True))
            elif not record.state.get("is_default"):
                actions.append(
                    ActionSpec(
                        "set-default",
                        f"Set this {direction} as default",
                        ActionKind.OPERATION,
                        parameters={"direction": direction},
                    )
                )
            if type(record.state.get("volume_percent")) is int:
                actions.extend(
                    (
                        ActionSpec("volume-up", "Volume +5%", ActionKind.OPERATION),
                        ActionSpec("volume-down", "Volume −5%", ActionKind.OPERATION),
                    )
                )
            actions.append(
                ActionSpec(
                    "mute",
                    "Unmute" if record.state.get("muted") else "Mute",
                    ActionKind.OPERATION,
                    parameters={
                        "direction": direction,
                        "desired_muted": not bool(record.state.get("muted")),
                    },
                )
            )
            return tuple(actions)
        if record.kind == "bluetooth-adapter":
            powered = bool(record.state.get("powered"))
            power = ActionSpec(
                "set-adapter-power",
                "Turn Bluetooth off" if powered else "Turn Bluetooth on",
                ActionKind.CONFIRM if powered else ActionKind.OPERATION,
                parameters={"desired_on": not powered},
                confirmation="Turn off adapter hci0? Headphones will disconnect; pairings stay.",
            )
            return (power, ActionSpec("start-discovery", "Find devices", ActionKind.OPERATION)) if powered else (power,)
        connected = bool(record.state.get("connected"))
        actions = [
            ActionSpec(
                "set-device-connection",
                "Disconnect" if connected else "Connect",
                ActionKind.CONFIRM if connected else ActionKind.OPERATION,
                parameters={"desired_connected": not connected, "device_revision": self._revision(record)},
                confirmation=f"Disconnect {record.title}?" if connected else "",
            ),
        ]
        if record.state.get("paired") and record.state.get("powered") and record.state.get("address"):
            trusted = bool(record.state.get("trusted"))
            actions.append(ActionSpec(
                "set-device-trust", "Stop trusting device" if trusted else "Trust device", ActionKind.CONFIRM,
                {"desired_trusted": not trusted}, "Change trust for this device?",
            ))
            actions.append(ActionSpec(
                "forget-device", "Forget device", ActionKind.CONFIRM,
                {"device_address": record.state["address"]},
                "Remove this pairing from this adapter? You’ll need to pair again to reconnect.",
                enabled=record.state.get("connected") is False, disabled_reason="Disconnect this device first",
            ))
        return tuple(actions)

    def execute(self, request: OperationRequest) -> OperationResult:
        self._ensure_open()
        record = self._records.get(request.target)
        if record is None:
            return OperationResult(ResultKind.UNAVAILABLE, "Target no longer exists")
        if record.availability != Availability.AVAILABLE and request.action_id != "forget-network":
            return OperationResult(ResultKind.UNAVAILABLE, "Target is unavailable")
        action = request.action_id
        parameters = dict(request.parameters)
        self.events.append(
            {
                "event": "execute",
                "utility": self.utility.value,
                "target": request.target.stable_id,
                "action": action,
                "parameters": parameters,
            }
        )
        if action.startswith("move-") and record.kind == "audio-stream":
            if not any(a.action_id == action and a.parameters == parameters for a in self.actions(record.ref)):
                return OperationResult(ResultKind.ERROR, "Review the current stream")
            output = self._records[TargetRef("audio-output", parameters["output"])]
            record.state["output"] = output.ref.stable_id
            record.details["Output"] = output.title
            self._bump(record)
            return OperationResult(ResultKind.COMPLETE, "Playback moved", self._snapshot_target(record))
        if action in {"forget-network", "forget-device", "set-device-trust"}:
            current = next((a for a in self.actions(record.ref) if a.action_id == action and a.enabled), None)
            if not current or parameters != current.parameters or request.expected_revision != self._revision(record):
                return OperationResult(ResultKind.ERROR, "Review the current target again")
            if action == "set-device-trust":
                record.state["trusted"] = parameters["desired_trusted"]
                self._bump(record)
                return OperationResult(ResultKind.COMPLETE, "Trust updated", self._snapshot_target(record))
            del self._records[record.ref]
            return OperationResult(ResultKind.COMPLETE, f"Forgot {record.title}.")
        if action in {"disconnect", "connect", "set-wifi-radio", "set-device-connection", "set-adapter-power"} and request.expected_revision != self._revision(record):
            return OperationResult(ResultKind.UNAVAILABLE, "Target state changed; refresh and review the action")
        if action in {"volume-up", "volume-down"}:
            volume = record.state.get("volume_percent")
            if type(volume) is not int:
                return OperationResult(ResultKind.UNAVAILABLE, "Volume is unknown for this device")
            direction = 5 if action == "volume-up" else -5
            updated = min(100, max(0, volume + direction))
            record.state["volume_percent"] = updated
            record.details["Volume"] = f"{updated}%"
            self._bump(record)
            return OperationResult(ResultKind.COMPLETE, f"Volume {updated}%", self._snapshot_target(record))
        if action == "mute":
            desired = parameters.get("desired_muted")
            if type(desired) is not bool:
                return OperationResult(ResultKind.ERROR, "Mute action has no explicit desired state")
            record.state["muted"] = desired
            record.details["Mute"] = "Muted" if desired else "Unmuted"
            self._bump(record)
            return OperationResult(ResultKind.COMPLETE, record.details["Mute"], self._snapshot_target(record))
        if action == "set-default":
            direction = parameters.get("direction")
            if direction not in {"input", "output"}:
                return OperationResult(ResultKind.ERROR, "Default action has an invalid direction")
            for other in self._records.values():
                if other.kind.startswith("audio-") and other.state.get("direction") == direction:
                    value = other is record
                    if other.state.get("is_default") != value:
                        other.state["is_default"] = value
                        other.details["Default"] = "Yes" if value else "No"
                        self._bump(other)
            return OperationResult(ResultKind.COMPLETE, "Default device updated", self._snapshot_target(record))
        if action == "disconnect":
            if record.kind != "connection" or not record.state.get("connected"):
                return OperationResult(ResultKind.UNAVAILABLE, "Connection is no longer active")
            record.state["connected"] = False
            self._bump(record)
            return OperationResult(ResultKind.COMPLETE, f"Disconnected {record.title} on {record.state['adapter']}", self._snapshot_target(record))
        if action == "set-wifi-radio":
            desired = parameters.get("desired_on")
            if type(desired) is not bool:
                return OperationResult(ResultKind.ERROR, "Wi-Fi radio action has no explicit desired state")
            record.state["powered"] = desired
            for other in self._records.values():
                if other.kind == "radio":
                    self._bump(other)
            return OperationResult(ResultKind.COMPLETE, "Global Wi-Fi radio updated", self._snapshot_target(record))
        if action == "connect":
            persistence = parameters.get("persistence")
            if not bool(record.state.get("saved")) and persistence not in {"remember", "once"}:
                return OperationResult(ResultKind.ERROR, "Choose remember or once before connecting")
            if bool(record.state.get("saved")):
                persistence = "existing"
            pending = PendingRef(request.request_id, record.ref, record.revision)
            self._pending[pending.request_id] = _Pending(pending, self.utility, persistence)
            return OperationResult(
                ResultKind.NEEDS_SECRET,
                "Password entry is required",
                target=self._snapshot_target(record),
                pending=pending,
                secret_prompt=f"Password for {record.title}",
            )
        if action == "start-discovery" and record.kind == "bluetooth-adapter" and record.state.get("powered"):
            return OperationResult(ResultKind.COMPLETE, "Fixture search complete", self._snapshot_target(record))
        if action == "set-device-connection":
            desired = parameters.get("desired_connected")
            if type(desired) is not bool:
                return OperationResult(ResultKind.ERROR, "Bluetooth action has no explicit desired state")
            record.state["connected"] = desired
            record.details["Connected"] = "Yes" if desired else "No"
            self._bump(record)
            return OperationResult(ResultKind.COMPLETE, "Bluetooth connection state updated", self._snapshot_target(record))
        if action == "set-adapter-power":
            desired = parameters.get("desired_on")
            if type(desired) is not bool:
                return OperationResult(ResultKind.ERROR, "Bluetooth power action has no explicit desired state")
            record.state["powered"] = desired
            self._bump(record)
            return OperationResult(ResultKind.COMPLETE, "Bluetooth adapter power updated", self._snapshot_target(record))
        if action == "advanced-settings":
            return OperationResult(ResultKind.COMPLETE, "Fixture advanced settings handoff only")
        return OperationResult(ResultKind.ERROR, "Fixture does not implement this action")

    def provide_secret(self, pending: PendingRef, secret_stream: BinaryIO) -> OperationResult:
        self._ensure_open()
        operation = self._pending.get(pending.request_id)
        if operation is None or operation.ref != pending:
            return OperationResult(ResultKind.UNAVAILABLE, "Credential request is no longer active")
        # Consume without retaining or recording bytes. This is an inert transport
        # proof; it does not represent a real NetworkManager secret policy.
        secret = secret_stream.read(4097)
        if len(secret) > 4096:
            del secret
            self._pending.pop(pending.request_id, None)
            return OperationResult(ResultKind.ERROR, "Credential exceeds the fixture limit")
        operation.secret_received = True
        self.events.append(
            {
                "event": "secret-received",
                "request_id": pending.request_id,
                "bytes": len(secret),
                "secret_recorded": False,
            }
        )
        del secret
        return OperationResult(
            ResultKind.PENDING,
            "Fixture request accepted; waiting for the next owned refresh",
            target=self._snapshot_target(self._records[pending.target]),
            pending=pending,
            can_cancel_connection=True,
        )

    def refresh(self, pending: PendingRef) -> OperationResult:
        self._ensure_open()
        operation = self._pending.get(pending.request_id)
        if operation is None or operation.ref != pending:
            return OperationResult(ResultKind.UNAVAILABLE, "Pending request is no longer active")
        operation.refresh_count += 1
        self.events.append({"event": "pending-refresh", "request_id": pending.request_id})
        if operation.refresh_count < self.complete_after_refresh:
            return OperationResult(ResultKind.PENDING, "Still connecting", pending=pending, can_cancel_connection=True)
        self._pending.pop(pending.request_id, None)
        record = self._records.get(pending.target)
        if record is None:
            return OperationResult(ResultKind.UNAVAILABLE, "Target disappeared during the fixture request")
        if self.utility == Utility.NETWORK:
            if record.kind in {"access-point", "device"}:
                for other in self._records.values():
                    if other.kind == "connection" and other.state.get("connected"):
                        other.state["connected"] = False
                        self._bump(other)
                record.state["connected"] = True
                record.status = "Connected"
                record.details["Status"] = "Connected"
                self._bump(record)
        return OperationResult(ResultKind.COMPLETE, "Connected · fixture address 192.0.2.42", self._snapshot_target(record))

    def cancel(self, pending: PendingRef) -> OperationResult:
        self._ensure_open()
        operation = self._pending.pop(pending.request_id, None)
        if operation is None or operation.ref != pending:
            return OperationResult(ResultKind.UNAVAILABLE, "Pending request is no longer active")
        self.events.append({"event": "pending-cancelled", "request_id": pending.request_id})
        record = self._records.get(pending.target)
        return OperationResult(ResultKind.CANCELLED, "Fixture request cancelled", self._snapshot_target(record) if record else None)

    def set_external_volume(self, ref: TargetRef, value: int | None) -> None:
        """Test hook proving relative volume actions use a fresh observation."""

        record = self._records[ref]
        record.state["volume_percent"] = value
        record.details["Volume"] = "Unknown" if value is None else f"{value}%"
        self._bump(record)

    def _bump(self, record: _Record) -> None:
        record.revision += 1
        record.status = self._status(record)

    def close(self) -> None:
        self._closed = True
        self._pending.clear()
        self.events.append({"event": "closed"})


def prompt_secret_fixture(prompt: str, secret: bytes) -> tuple[OperationResult, FixtureBackend]:
    """Small unit-test convenience; the secret is passed only as a memory pipe."""

    backend = FixtureBackend(Utility.NETWORK)
    target = TargetRef("access-point", "nm:ap:studio:wlan0:01")
    request = OperationRequest("fixture", str(uuid.uuid4()), target, "connect", "fixture-1", {"persistence": "remember"})
    result = backend.execute(request)
    if result.kind != ResultKind.NEEDS_SECRET or result.pending is None:
        return result, backend
    provided = backend.provide_secret(result.pending, io.BytesIO(secret))
    return provided, backend


class FixturePower:
    """Inert provider for the production Power rows and operations."""

    def __init__(self):
        from .idle import Overrides
        self.owner = ":test.power"
        self.data = {"ActiveProfile": "balanced",
                     "Profiles": [{"Profile": name} for name in ("power-saver", "balanced", "performance")]}
        self.source = {"IsPresent": True, "State": 2, "Percentage": 76, "TimeToEmpty": 16320}
        self.override = Overrides()
        self.allowed = True
        self.changes = []

    def battery(self):
        return self.source

    def profiles(self):
        from .power import PROVIDERS
        return self.owner, PROVIDERS[0][0], self.data

    def set_profile(self, owner, iface, profile):
        self.changes.append(profile)
        self.data["ActiveProfile"] = profile

    def policy(self):
        self.override.reconcile(self.allowed)
        return self.owner, dict(**self.override.status(), source="battery", lid="open", allowed=self.allowed,
                                monitor=600, lock=0, suspend=1800, closed=600)

    def change(self, owner, revision, mode, seconds):
        self.override.change(revision, mode, seconds, self.allowed)
        self.changes.append((mode, seconds))


class FixtureDisplay:
    """One panel and two named layouts, with a controllable monotonic clock."""

    def __init__(self):
        import time
        self.clock = time.monotonic
        self.brightness = 45
        self.scale = 1.25
        self.mode = 0
        self.profile = "Desk"
        self.serial = "fixture-monitor"
        self.changes = []

    def panels(self):
        from .display import Light
        return [(Light("backlight", "Panel", "Panel", "panel"), (self.brightness, 100))]

    def external(self, _):
        return None

    def adjust(self, light, delta):
        self.brightness = min(100, max(1, self.brightness + delta * 5))
        self.changes.append(("brightness", self.brightness))
        return self.brightness

    def layout(self):
        from .layout import Layout
        return Layout("fixture", {"eDP-1": {
            "name": "eDP-1", "model": "Built-in display", "serial": self.serial,
            "logical": {"scale": self.scale}, "current_mode": self.mode,
            "modes": [{"width": 1920, "height": 1080, "refresh_rate": 60000},
                      {"width": 1600, "height": 900, "refresh_rate": 60000}],
        }}, {"current": self.profile, "names": ("Desk", "Reading"), "config": "fixture", "socket": "fixture"})

    def preview(self, revision, kind, name, value):
        from .layout import TRIAL_SECONDS
        layout = self.layout()
        assert layout.revision == revision
        before = self.profile, self.scale, self.mode
        self.changes.append((kind, value))
        if kind == "profile":
            self.profile = value
        elif kind == "scale":
            self.scale = float(value)
        else:
            self.mode = layout.options(kind, name).index(value)
        end = self.clock() + TRIAL_SECONDS
        peer = self

        class Trial:
            def remaining(self):
                import math
                return max(0, math.ceil(end - peer.clock()))

            def finish(self, keep):
                if keep and self.remaining():
                    return "kept"
                peer.profile, peer.scale, peer.mode = before
                return "reverted"
        return Trial()
