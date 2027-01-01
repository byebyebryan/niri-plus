"""Bounded PulseAudio-compatible controls; native servers retain ownership."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import re
import shutil
import subprocess
from typing import Callable

from .model import (
    ActionKind, ActionSpec, Availability, DetailFact, DetailsSnapshot,
    InventorySnapshot, OperationRequest, OperationResult, PendingRef, ResultKind,
    TargetRef, TargetSnapshot, Utility,
)


NORMAL_VOLUME = 65536
HEADSET_PROFILE = re.compile(r"(?:a2dp[-_]sink|(?:headset|handsfree)[-_]head[-_]unit)(?:[-_][A-Za-z0-9_.-]+)?")


class AudioError(RuntimeError):
    pass


@dataclass(frozen=True)
class _Node:
    target: TargetSnapshot
    name: str
    direction: str
    values: tuple[int, ...]
    muted: bool | None
    index: int
    choices: tuple[ActionSpec, ...] = ()


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _channels(record):
    volume = record.get("volume")
    if not isinstance(volume, dict) or len(volume) > 32:
        return ()
    values = []
    for channel in volume.values():
        value = channel.get("value") if isinstance(channel, dict) else None
        if type(value) is not int or not 0 <= value <= 2**31 - 1:
            return ()
        values.append(value)
    return tuple(values)


def default_action(direction: str) -> ActionSpec:
    # Clients can appear between inspection and submission. Always review the
    # possible effect, including when recording activity cannot be observed.
    impact = ("Active recordings and calls may switch to this input."
              if direction == "input" else "Active playback and calls may switch to this output.")
    return ActionSpec("set-default", "Set default", ActionKind.CONFIRM, {"direction": direction},
                      confirmation=impact, description=impact)


def _volume_matches(before, requested, observed):
    if not observed or len(observed) != len(requested):
        return False
    if before == requested:
        return observed == before
    # Near a limit the whole step can fit inside the half-point rounding
    # allowance. The peak must still move in the requested direction.
    peak = max(before)
    if (max(requested) - peak) * (max(observed) - peak) <= 0:
        return False
    return all(abs(a - b) <= NORMAL_VOLUME // 200 for a, b in zip(requested, observed))


def _playback(epoch, records, outputs):
    # Keep media titles, file names and browser URLs out of menu metadata.
    for record in records[:128]:
        if not isinstance(record, dict) or type(record.get("index")) is not int or record["index"] < 0:
            continue
        index = record["index"]
        props = record.get("properties")
        if not isinstance(props, dict):
            continue
        serial, client = props.get("object.serial"), record.get("client")
        if serial is None and (type(client) is not int or client < 0):
            continue
        app = str(props.get("application.name") or props.get("application.process.binary") or "Application")
        app = app.replace("\0", "")[:100] or "Application"
        ref = TargetRef("audio-stream", _digest([epoch, "stream", index, serial, client, app,
                                                props.get("application.process.id"), props.get("application.id")]))
        sink = outputs.get(record.get("sink")) if type(record.get("sink")) is int else None
        route = sink.target.title[:96] if sink else "Output unknown"
        values = _channels(record)
        volume = round(max(values) * 100 / NORMAL_VOLUME) if values else None
        level = f"{volume}%" if volume is not None else "Volume unknown"
        muted = record.get("mute") if type(record.get("mute")) is bool else None
        state = {"direction": "playback", "volume_percent": volume, "muted": muted,
                 "output": sink.target.ref.stable_id if sink else None}
        status = "Paused" if record.get("corked") else "Playback"
        summary = f"{route} · {level}"
        if muted is not None:
            summary += " · " + ("Muted" if muted else "Unmuted")
        facts = (DetailFact("Application", app), DetailFact("Stream", str(index)),
                 DetailFact("Output", route), DetailFact("Volume", level),
                 DetailFact("Mute", "Unknown" if muted is None else "On" if muted else "Off"))
        target = TargetSnapshot(ref, f"{app} · #{index}", summary, Availability.AVAILABLE,
                                _digest([ref.to_json(), state, values]), status=status, facts=facts, state=state,
                                filter_terms=("playback", "application", "stream", route))
        choices = []
        for other in outputs.values():
            if not sink or other is sink or other.target.availability != Availability.AVAILABLE:
                continue
            output = other.target.ref.stable_id
            choices.append(ActionSpec("move-" + output, f"Move to {other.target.title[:100]} · #{other.index}",
                                      ActionKind.OPERATION, {"output": output, "from": sink.target.ref.stable_id},
                                      description="Move only this stream · keep the default output", quick=True))
        yield _Node(target, str(index), "playback", values, muted, index, tuple(choices))


def _headsets(epoch, cards):
    # Advertise only positive, server-reported headset playback/call profiles.
    for card in cards[:64]:
        if not isinstance(card, dict):
            continue
        props, profiles = card.get("properties"), card.get("profiles")
        index, name, active = card.get("index"), card.get("name"), card.get("active_profile")
        if isinstance(active, dict):
            active = active.get("name")
        if (not isinstance(props, dict) or not isinstance(profiles, dict) or type(index) is not int or index < 0
                or not isinstance(name, str) or not name.startswith("bluez_card.") or "\0" in name
                or not isinstance(active, str) or not active or active == "off"):
            continue
        ref = TargetRef("audio-card", _digest([epoch, "card", name, index, props.get("object.serial")]))
        title = str(props.get("device.description") or props.get("device.nick") or "Bluetooth audio")
        title = title.replace("\0", "")[:84] or "Bluetooth audio"
        choices = []
        current = active[:128]
        for profile, info in profiles.items():
            if not isinstance(info, dict) or not isinstance(profile, str):
                continue
            label = str(info.get("description") or profile).replace("\0", "")[:128]
            if profile == active:
                current = label or current
                continue
            if (info.get("available") not in (True, "yes", "available") or not label
                    or not HEADSET_PROFILE.fullmatch(profile) or len(profile) > 128):
                continue
            choices.append(ActionSpec(
                "card-profile-" + _digest(profile), label, ActionKind.CONFIRM, {"profile": profile},
                f"Switch {title} to {label}? Playback or microphone use may be interrupted.",
                description=profile,
            ))
        # A profile switch can remove every alternative. Keep the current
        # headset visible so that the selected change can still be verified.
        if not choices and not HEADSET_PROFILE.fullmatch(active):
            continue
        revision = _digest([ref.to_json(), active, [a.action_id for a in choices]])
        target = TargetSnapshot(ref, f"{title} · #{index}", current, Availability.AVAILABLE, revision,
                                status="Headset profile", filter_terms=("headphones", "call", "bluetooth", "music"),
                                state={"direction": "profile", "profile": active[:128]},
                                facts=(DetailFact("Card", title), DetailFact("Profile", current)))
        yield _Node(target, name, "profile", (), None, index, tuple(choices))


class AudioBackend:
    """Each explicit action re-reads server identity, device identity and values."""

    def __init__(self, *, runner: Callable = subprocess.run, pactl: str | None = None):
        self._run = runner
        self._pactl = pactl or shutil.which("pactl") or "pactl"
        self._nodes: dict[TargetRef, _Node] = {}
        self._results: dict[str, tuple[str, OperationResult]] = {}

    def _call(self, *arguments: str, read_json: bool = False):
        try:
            result = self._run(
                [self._pactl, "--format=json", *arguments],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=4, check=False, text=True,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise AudioError("Audio server request unavailable or timed out; refresh before retrying") from error
        if result.returncode:
            raise AudioError("Audio server rejected the request; refresh or open the advanced mixer")
        if not read_json:
            return None
        if len(result.stdout) > 8 * 1024 * 1024:
            raise AudioError("Audio inventory exceeds the supported size")
        try:
            return json.loads(result.stdout)
        except (ValueError, TypeError) as error:
            raise AudioError("Audio server returned an unreadable inventory") from error

    @staticmethod
    def _epoch(info: object) -> str:
        if not isinstance(info, dict) or not info.get("server_name") or not info.get("cookie"):
            raise AudioError("Audio server identity is unavailable")
        return _digest([info.get("server_string"), info["server_name"], str(info["cookie"])])

    def _read_nodes(self, focus: str | None = None) -> None:
        # A pinned adjustment needs its own device family and server epoch.
        # Only playback depends on a second family (its output destinations).
        epoch = self._epoch(self._call("info", read_json=True))
        sinks = self._call("list", "sinks", read_json=True) if focus in (None, "audio-output", "audio-stream") else []
        sources = self._call("list", "sources", read_json=True) if focus in (None, "audio-input") else []
        extras = {"sink-inputs": [], "cards": []}
        for kind, family in (("sink-inputs", "audio-stream"), ("cards", "audio-card")):
            if focus not in (None, family):
                continue
            try:
                rows = self._call("list", kind, read_json=True)
                extras[kind] = rows if isinstance(rows, list) else []
            except AudioError:
                if focus:
                    raise
        info = self._call("info", read_json=True)
        if epoch != self._epoch(info):
            raise AudioError("Audio server changed during refresh; retry against the new server")
        nodes: dict[TargetRef, _Node] = {}
        for direction, records, default_key in (
            ("output", sinks, "default_sink_name"),
            ("input", sources, "default_source_name"),
        ):
            if not isinstance(records, list) or len(records) > 2048:
                raise AudioError("Audio device inventory is invalid")
            for record in records:
                if not isinstance(record, dict):
                    raise AudioError("Audio device record is invalid")
                name, index = record.get("name"), record.get("index")
                if not isinstance(name, str) or not name or "\0" in name or type(index) is not int:
                    raise AudioError("Audio device identity is invalid")
                properties = record.get("properties") or {}
                if not isinstance(properties, dict):
                    properties = {}
                serial = properties.get("object.serial", index)
                ref = TargetRef("audio-" + direction, _digest([epoch, direction, name, index, serial]))
                active_port = record.get("active_port")
                if isinstance(active_port, dict):
                    active_port = active_port.get("name")
                port = next((p for p in (record.get("ports") or []) if isinstance(p, dict) and p.get("name") == active_port), {})
                unavailable = port.get("availability") in {"no", "not available", "unavailable"}
                availability = Availability.UNAVAILABLE if unavailable else Availability.AVAILABLE
                values = _channels(record)
                volume = round(max(values) / NORMAL_VOLUME * 100) if values else None
                muted = record.get("mute") if type(record.get("mute")) is bool else None
                is_default = name == info.get(default_key)
                role = "Default " + direction if is_default else direction.capitalize()
                mute_label = "Muted" if muted is True else "Unmuted" if muted is False else "Mute state unknown"
                summary = " · ".join([
                    direction.capitalize() if unavailable else "",
                    f"{volume}%" if volume is not None else "Volume unknown", mute_label,
                ]).removeprefix(" · ")
                title = str(record.get("description") or properties.get("device.description") or name)
                facts = (
                    DetailFact("Direction", direction), DetailFact("Native device", name),
                    DetailFact("Default", "Yes" if is_default else "No"),
                    DetailFact("Volume", f"{volume}%" if volume is not None else "Unknown"),
                    DetailFact("Mute", mute_label),
                    DetailFact("Server state", str(record.get("state") or "Unknown")),
                    DetailFact("Port availability", str(port.get("availability") or "Unknown")),
                )
                state = {"direction": direction, "volume_percent": volume, "muted": muted, "is_default": is_default}
                revision = _digest([ref.to_json(), title, active_port, values, muted, info.get(default_key), unavailable])
                target = TargetSnapshot(
                    ref, title[:4096], summary, availability, revision,
                    status="Unavailable" if unavailable else role,
                    active=is_default, filter_terms=(name[:512], direction, mute_label),
                    facts=facts, state=state,
                )
                nodes[ref] = _Node(target, name, direction, values, muted, index)
        outputs = {node.index: node for node in nodes.values() if node.direction == "output"}
        for group in (_playback(epoch, extras["sink-inputs"], outputs), _headsets(epoch, extras["cards"])):
            for node in group:
                nodes[node.target.ref] = node
        self._nodes = nodes

    def _observe(self) -> InventorySnapshot:
        self._read_nodes()
        order = {"output": 0, "input": 1, "playback": 2, "profile": 3}
        ordered = sorted(self._nodes.values(), key=lambda n: (order[n.direction], not n.target.active,
                                                              n.target.title.casefold(), n.name))
        default_output = next((n.target.title for n in ordered if n.direction == "output" and n.target.active), "Unknown")
        default_input = next((n.target.title for n in ordered if n.direction == "input" and n.target.active), "Unknown")
        return InventorySnapshot(
            Utility.AUDIO, _digest([n.target.revision for n in ordered]),
            datetime.now(timezone.utc).isoformat(), tuple(n.target for n in ordered),
            notice=f"Default output: {default_output[:88]} · input: {default_input[:88]}. Active audio may follow a new default.",
        )

    def snapshot(self, utility: Utility = Utility.AUDIO) -> InventorySnapshot:
        if utility != Utility.AUDIO:
            return InventorySnapshot(Utility.AUDIO, "unavailable", datetime.now(timezone.utc).isoformat(), (), "This adapter owns Audio only")
        try:
            return self._observe()
        except (AudioError, ValueError) as error:
            self._nodes = {}
            return InventorySnapshot(Utility.AUDIO, "unavailable", datetime.now(timezone.utc).isoformat(), (), str(error))

    def _node(self, ref: TargetRef) -> _Node:
        self._read_nodes(ref.kind)
        if ref not in self._nodes:
            raise AudioError("Audio device or server changed; refresh and select the current device")
        return self._nodes[ref]

    def target(self, ref: TargetRef) -> TargetSnapshot | None:
        try:
            return self._node(ref).target
        except (AudioError, ValueError):
            return None

    def details(self, ref: TargetRef) -> DetailsSnapshot | None:
        target = self.target(ref)
        if target is None:
            return None
        return DetailsSnapshot(ref, target.title, target.facts, target.revision)

    def actions(self, ref: TargetRef) -> tuple[ActionSpec, ...]:
        return self.inspect_target(ref)[1]

    def inspect_target(self, ref: TargetRef) -> tuple[TargetSnapshot | None, tuple[ActionSpec, ...]]:
        try:
            node = self._node(ref)
        except (AudioError, ValueError):
            return None, ()
        return node.target, self._actions(node)

    @staticmethod
    def _actions(node: _Node) -> tuple[ActionSpec, ...]:
        if node.target.availability == Availability.UNAVAILABLE:
            return ()
        if node.direction == "profile":
            return node.choices
        actions = list(node.choices)
        if node.direction in ("output", "input") and not node.target.active:
            actions.append(default_action(node.direction))
        for action_id, label in (("volume-up", "Volume +5%"), ("volume-down", "Volume −5%")):
            actions.append(ActionSpec(action_id, label, ActionKind.OPERATION, {"direction": node.direction},
                                      enabled=bool(node.values), disabled_reason="Volume is unknown" if not node.values else ""))
        if node.muted is not None:
            actions.append(ActionSpec("mute", "Unmute" if node.muted else "Mute", ActionKind.OPERATION,
                                      {"direction": node.direction, "desired_muted": not node.muted}))
        return tuple(actions)

    def execute(self, request: OperationRequest) -> OperationResult:
        signature = _digest([request.invocation_id, request.target.to_json(), request.action_id, request.expected_revision, dict(request.parameters)])
        previous = self._results.get(request.request_id)
        if previous:
            return previous[1] if previous[0] == signature else OperationResult(ResultKind.ERROR, "Request identity was reused for another operation")
        try:
            node = self._node(request.target)
            if node.target.availability == Availability.UNAVAILABLE:
                raise AudioError("Audio device is unavailable; no setting was changed")
            if request.parameters.get("direction", node.direction) != node.direction:
                raise AudioError("Audio direction changed; select the current device")
            command_part = {"output": "sink", "input": "source", "playback": "sink-input"}.get(node.direction)
            choice = next((a for a in node.choices if a.action_id == request.action_id and
                           a.parameters == request.parameters), None)
            if choice:
                if node.target.revision != request.expected_revision:
                    raise AudioError("Audio routing changed. Review the current stream or profile.")
                if node.direction == "playback":
                    output = self._nodes[TargetRef("audio-output", choice.parameters["output"])]
                    self._call("move-sink-input", node.name, output.name)
                else:
                    self._call("set-card-profile", node.name, choice.parameters["profile"])
            elif not command_part:
                raise AudioError("The selected headset profile is unavailable.")
            elif request.action_id == "set-default" and node.direction in ("output", "input"):
                if (node.target.active or node.target.revision != request.expected_revision
                        or request.parameters != {"direction": node.direction}):
                    raise AudioError("The default or device changed. Review the current routing.")
                self._call("set-default-" + command_part, node.name)
            elif request.action_id in {"volume-up", "volume-down"}:
                if not node.values:
                    raise AudioError("Volume is unknown; refresh or open the advanced mixer")
                maximum = max(node.values)
                delta = 5 if request.action_id == "volume-up" else -5
                # Do not amplify beyond 100%. A pre-existing amplified device
                # can still be reduced gradually instead of jumping to 100%.
                desired = maximum if delta > 0 and maximum >= NORMAL_VOLUME else max(0, maximum + round(NORMAL_VOLUME * delta / 100))
                if delta > 0 and maximum < NORMAL_VOLUME:
                    desired = min(NORMAL_VOLUME, desired)
                values = tuple(round(v * desired / maximum) for v in node.values) if maximum else tuple(desired for _ in node.values)
                self._call("set-" + command_part + "-volume", node.name, *(str(v) for v in values))
            elif request.action_id == "mute":
                desired_muted = request.parameters.get("desired_muted")
                if type(desired_muted) is not bool:
                    raise AudioError("Mute requires an explicit desired state")
                self._call("set-" + command_part + "-mute", node.name, "1" if desired_muted else "0")
            else:
                raise AudioError("Unsupported audio action")
            updated = self._node(request.target)
            observed = updated.target
            if choice:
                key = "output" if node.direction == "playback" else "profile"
                verified = observed.state.get(key) == choice.parameters[key]
            elif request.action_id == "set-default":
                verified = observed.active
            elif request.action_id == "mute":
                verified = updated.muted is desired_muted
            else:
                verified = _volume_matches(node.values, values, updated.values)
            result = OperationResult(
                ResultKind.COMPLETE if verified else ResultKind.ERROR,
                observed.summary if verified else "Could not verify the audio change. Refresh before retrying.",
                target=observed, actions=self._actions(updated),
            )
        except (AudioError, ValueError) as error:
            result = OperationResult(ResultKind.ERROR, str(error))
        self._results[request.request_id] = (signature, result)
        if len(self._results) > 128:
            self._results.pop(next(iter(self._results)))
        return result

    def provide_secret(self, pending: PendingRef, secret_stream) -> OperationResult:
        return OperationResult(ResultKind.ERROR, "Audio does not request credentials")

    def refresh(self, pending: PendingRef) -> OperationResult:
        return OperationResult(ResultKind.ERROR, "No pending audio request")

    def cancel(self, pending: PendingRef) -> OperationResult:
        return OperationResult(ResultKind.ERROR, "No pending audio request")

    def close(self) -> None:
        self._nodes.clear()
        self._results.clear()
