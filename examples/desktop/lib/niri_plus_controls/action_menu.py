"""Selectable actions for a pinned target or pending request."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from .appearance import ControlsAppearance
from .model import ActionKind, ActionSpec, PendingRef, TargetRef, TargetSnapshot
from .rofi import RofiRow, _escape, _message


FORGET_ACTIONS = frozenset({"forget-network", "forget-device"})

# Opt in to shortcuts. New operations are visible with the arrows by default.
QUICK_ACTIONS = frozenset({
    "volume-up", "volume-down", "mute",
    "details", "back", "set-default", "connect", "disconnect", "set-device-connection",
    "set-wifi-radio", "rescan", "set-adapter-power", "start-discovery", "pair-device",
    "close-menu", "show-results", "stop-waiting", "cancel-pairing", "cancel-connection",
})


def _description(action: ActionSpec, target: TargetSnapshot | None, parent: str) -> str:
    if not action.enabled:
        return action.disabled_reason or "Unavailable"
    if action.description:
        return action.description
    state = target.state if target else {}
    if action.action_id == "connect":
        if action.kind == ActionKind.CONFIRM:
            return "Review which connection would be replaced"
        if state.get("saved") is False:
            return "Choose whether to save this network"
        return "Use the saved profile"
    if action.action_id == "set-device-connection":
        if action.parameters.get("desired_connected"):
            return "Reconnect this paired device"
        return "Keep pairing and trust" if state.get("paired") else "End this connection"
    if action.action_id == "disconnect" and target and target.ref.kind == "wifi-profile":
        return "Keep the saved profile"
    return {
        "back": f"Return to {parent}",
        "details": {"Bluetooth": "View address, adapter and status", "Network": "View connection information",
                    "Saved networks": "View connection information"}.get(parent, "View current settings and status"),
        "disconnect": "End this connection",
        "set-default": "Choose this device for new streams",
        "volume-up": "Press Enter again to repeat · up to 100%",
        "volume-down": "Press Enter again to repeat",
        "mute": "Keep the current volume level",
        "set-wifi-radio": "Affects all managed Wi-Fi adapters",
        "rescan": "Look for nearby networks on this adapter",
        "set-adapter-power": "Change power for this Bluetooth adapter",
        "start-discovery": "Search nearby for up to 20 seconds",
        "pair-device": "Check the device before pairing",
        "set-device-trust": "Keep the pairing and current connection",
        "forget-network": "Remove this saved profile from this computer",
        "forget-device": "Remove this pairing from this adapter",
        "close-menu": "Leave the progress view",
        "show-results": "End this search and show the devices found so far",
        "stop-waiting": "Stop checking progress without reversing the request",
        "cancel-pairing": "Ask Bluetooth to cancel this pairing attempt",
        "cancel-connection": "Cancel this connection attempt",
    }.get(action.action_id, "")


@dataclass(frozen=True, slots=True)
class ActionMenu:
    actions: tuple[ActionSpec, ...]
    target: TargetRef
    revision: str
    pending: PendingRef | None

    def _info(self, action: ActionSpec) -> dict[str, object]:
        return {
            "schema_version": 1, "row": "action", "action": action.action_id,
            "target": self.target.to_json(), "revision": self.revision,
            "pending": self.pending.to_json() if self.pending else None,
        }

    def selected(self, selected: tuple[str, Mapping[str, object]] | None) -> ActionSpec | None:
        # Arrow keys and pointer movement do not update the script's UIState.
        # Rofi returns the actual highlighted row on each Tab or Enter.
        if selected and selected[0] == "action":
            return next((a for a in self.actions if self._info(a) == selected[1]), None)
        return None

    def cycle(self, current: ActionSpec, direction: int) -> ActionSpec:
        start = self.actions.index(current)
        for offset in range(1, len(self.actions) + 1):
            candidate = self.actions[(start + direction * offset) % len(self.actions)]
            if candidate.enabled and (candidate.action_id in QUICK_ACTIONS or candidate.quick):
                return candidate
        return current

    def rows(self, target: TargetSnapshot | None, parent: str, appearance: ControlsAppearance) -> list[RofiRow]:
        rows = []
        for action in self.actions:
            label = action.label + ("…" if action.enabled and action.kind == ActionKind.CONFIRM else "")
            title = f"<b>{_escape(label)}</b>"
            if not action.enabled:
                title = f'<span foreground="{appearance.colors["muted"]}">{title}</span>'
            elif action.action_id in FORGET_ACTIONS:
                title = f'<span foreground="{appearance.colors["warning"]}">{title}</span>'
            detail = _escape(_description(action, target, parent))
            display = f'{title}\n<span size="smaller" foreground="{appearance.colors["secondary"]}">{detail}</span>'
            rows.append(RofiRow(label, display, self._info(action), selectable=action.enabled))
        return rows

    def message(self, context: str, notice: str) -> str:
        keys = "<b>↑↓</b>  Move     <b>Enter</b>  Choose"
        if sum(a.enabled and (a.action_id in QUICK_ACTIONS or a.quick) for a in self.actions) > 1:
            keys += "     <b>Tab</b>  Quick actions"
        return _message(keys + "     <b>Alt+R</b>  Refresh", context, notice)
