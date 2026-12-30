"""Rofi script-mode controls state machine."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
import io
import uuid
from typing import Callable, Mapping, Sequence

from .action_menu import FORGET_ACTIONS, ActionMenu
from .appearance import ControlsAppearance
from .inventory import SAVED, PickerInventory
from .model import (
    ActionKind,
    ActionSpec,
    Availability,
    ControlsBackend,
    DetailFact,
    InventorySnapshot,
    OperationRequest,
    OperationResult,
    PendingRef,
    ResultKind,
    TargetRef,
    TargetSnapshot,
    Utility,
    _safe_parameters,
)
from .rofi import (
    ROFI_RETV_CUSTOM_1,
    ROFI_RETV_CUSTOM_19,
    ROFI_RETV_CUSTOM_INPUT,
    ROFI_RETV_CUSTOM_7,
    ROFI_RETV_CUSTOM_8,
    ROFI_RETV_SELECTED,
    RofiFrame,
    RofiRow,
    ScriptRequest,
    message_for_actions,
    message_for_rows,
    row_for_target,
    selected_info,
    _clean,
    _escape,
)


MAX_STATE_SIZE = 16 * 1024
MAX_PENDING_POLLS = 120
MAX_PROMPT_NAME = 40
LIST_ACTIONS = (
    ActionSpec("open", "Open", ActionKind.NAVIGATE),
    ActionSpec("details", "Details", ActionKind.DETAIL),
)
DETAILS = ActionSpec("details", "Details", ActionKind.DETAIL)
BACK = ActionSpec("back", "Back", ActionKind.BACK)
PENDING_ACTIONS = (
    ActionSpec("close-menu", "Close menu", ActionKind.NAVIGATE),
    ActionSpec("cancel-connection", "Cancel connection", ActionKind.OPERATION),
)
PENDING_BLUETOOTH_ACTIONS = (
    ActionSpec("close-menu", "Close menu", ActionKind.NAVIGATE),
    ActionSpec("stop-waiting", "Stop waiting", ActionKind.OPERATION),
)


class Page(StrEnum):
    LIST = "list"
    SAVED = "saved"
    TARGET = "target"
    ADJUST = "adjust"
    DETAILS = "details"
    CONFIRM = "confirm"
    AUTH_CONFIRM = "auth-confirm"
    OPEN_WARNING = "open-warning"
    CONNECT_CHOICE = "connect-choice"
    PENDING = "pending"


@dataclass(frozen=True, slots=True)
class UIState:
    schema_version: int
    invocation_id: str
    utility: Utility
    page: Page = Page.LIST
    action_id: str = "open"
    target: TargetRef | None = None
    parent_page: Page | None = None
    return_page: Page | None = None
    return_target: TargetRef | None = None
    return_previous: TargetRef | None = None
    return_next: TargetRef | None = None
    pending: PendingRef | None = None
    pending_action: str = ""
    pending_parameters: Mapping[str, object] = None  # type: ignore[assignment]
    pending_revision: str = ""
    persistence: str = ""
    confirmation: str = ""
    notice: str = ""
    pending_polls: int = 0
    visible_action_label: str = ""
    visible_action_parameters: Mapping[str, object] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.schema_version != 1:
            raise ValueError("unsupported controls state version")
        if not self.invocation_id or len(self.invocation_id) > 128:
            raise ValueError("invalid controls invocation id")
        if self.pending_polls < 0 or self.pending_polls > MAX_PENDING_POLLS:
            raise ValueError("pending poll count is invalid")
        if len(self.notice) > 1024 or len(self.confirmation) > 1024:
            raise ValueError("controls notice exceeds its limit")
        _safe_parameters(self.pending_parameters or {})
        _safe_parameters(self.visible_action_parameters or {})

    def payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "invocation_id": self.invocation_id,
            "utility": self.utility.value,
            "page": self.page.value,
            "action_id": self.action_id,
            "target": self.target.to_json() if self.target else None,
            "parent_page": self.parent_page.value if self.parent_page else None,
            "return_page": self.return_page.value if self.return_page else None,
            "return_target": self.return_target.to_json() if self.return_target else None,
            "return_previous": self.return_previous.to_json() if self.return_previous else None,
            "return_next": self.return_next.to_json() if self.return_next else None,
            "pending": self.pending.to_json() if self.pending else None,
            "pending_action": self.pending_action,
            "pending_parameters": dict(self.pending_parameters or {}),
            "pending_revision": self.pending_revision,
            "persistence": self.persistence,
            "confirmation": self.confirmation,
            "notice": self.notice,
            "pending_polls": self.pending_polls,
            "visible_action_label": self.visible_action_label,
            "visible_action_parameters": dict(self.visible_action_parameters or {}),
        }

    @classmethod
    def initial(cls, utility: Utility, invocation_id: str) -> UIState:
        return cls(1, invocation_id, utility)

    @classmethod
    def parse(cls, value: Mapping[str, object]) -> UIState:
        required = {
            "schema_version", "invocation_id", "utility", "page", "action_id", "target",
            "parent_page", "return_page", "return_target", "return_previous", "return_next", "pending",
            "pending_action", "pending_parameters", "pending_revision", "persistence",
            "confirmation", "notice", "pending_polls", "visible_action_label",
            "visible_action_parameters",
        }
        if set(value) != required:
            raise ValueError("controls state has an unexpected field set")
        def ref(name: str) -> TargetRef | None:
            item = value[name]
            return TargetRef.from_json(item) if item is not None else None
        pending = value["pending"]
        return cls(
            schema_version=value["schema_version"],  # type: ignore[arg-type]
            invocation_id=value["invocation_id"],  # type: ignore[arg-type]
            utility=Utility(value["utility"]),  # type: ignore[arg-type]
            page=Page(value["page"]),  # type: ignore[arg-type]
            action_id=value["action_id"],  # type: ignore[arg-type]
            target=ref("target"),
            parent_page=Page(value["parent_page"]) if value["parent_page"] is not None else None,
            return_page=Page(value["return_page"]) if value["return_page"] is not None else None,
            return_target=ref("return_target"),
            return_previous=ref("return_previous"),
            return_next=ref("return_next"),
            pending=PendingRef.from_json(pending) if pending is not None else None,
            pending_action=value["pending_action"],  # type: ignore[arg-type]
            pending_parameters=_safe_parameters(value["pending_parameters"]),  # type: ignore[arg-type]
            pending_revision=value["pending_revision"],  # type: ignore[arg-type]
            persistence=value["persistence"],  # type: ignore[arg-type]
            confirmation=value["confirmation"],  # type: ignore[arg-type]
            notice=value["notice"],  # type: ignore[arg-type]
            pending_polls=value["pending_polls"],  # type: ignore[arg-type]
            visible_action_label=value["visible_action_label"],  # type: ignore[arg-type]
            visible_action_parameters=_safe_parameters(value["visible_action_parameters"]),  # type: ignore[arg-type]
        )


class ControlsApp:
    """One active Rofi invocation, its backend, and its in-memory UI caches."""

    def __init__(
        self,
        utility: Utility | str,
        invocation_id: str,
        backend: ControlsBackend,
        appearance: ControlsAppearance,
        *,
        prompt_secret: Callable[[str], bytearray | None],
        advanced_available: bool = False,
    ):
        self.utility = Utility(utility)
        self.invocation_id = invocation_id
        self.backend = backend
        self.appearance = appearance
        self.prompt_secret = prompt_secret
        self.advanced_available = advanced_available
        self.launch_advanced = False
        self.launch_control: str | None = None
        self.reset_filter = False
        self._inventory: InventorySnapshot | None = None
        self._lists = PickerInventory(())
        self._targets: dict[TargetRef, TargetSnapshot] = {}
        self._actions: dict[TargetRef, tuple[ActionSpec, ...]] = {}
        self._wifi_scans: dict[TargetRef, PendingRef] = {}
        self._resume_state: UIState | None = None
        self._reconnect: tuple[TargetRef, str] | None = None
        self._review_id = ""
        self._authentication_prompt = ""

    def handle(self, request: ScriptRequest) -> str | None:
        if request.retv == 0 or not request.data:
            state = self._resume_state
            self._resume_state = None
            if state is None:
                state = UIState.initial(self.utility, self.invocation_id)
                self._refresh_inventory()
            elif state.target is not None and state.page != Page.PENDING:
                target = self._target(state.target, fresh=True)
                if target is None and state.page != Page.LIST:
                    state = replace(state, notice="Pinned target is unavailable after credential entry; no new action was run.")
            # Every newly owned Rofi process starts with the newline protocol;
            # the RS delimiter is negotiated in this first response, regardless
            # of which in-memory page it resumes (including pending/password).
            return replace(self._render(state), initial=True).render()
        try:
            state = UIState.parse(request.data)
        except (ValueError, TypeError, KeyError) as error:
            state = UIState.initial(self.utility, self.invocation_id)
            self._refresh_inventory()
            state = replace(state, notice=f"Picker state could not be restored: {_clean(str(error), limit=256)}")
            return self._render(state).render()
        if state.invocation_id != self.invocation_id or state.utility != self.utility:
            state = UIState.initial(self.utility, self.invocation_id)
            self._refresh_inventory()
            state = replace(state, notice="This picker state belongs to another invocation; reopened the inventory.")
            return self._render(state).render()
        if self._resume_state is None or state.payload() != self._resume_state.payload():
            # A callback from an older page must never restore a retired
            # operation or approve a different confirmation on this target.
            current = self._resume_state or UIState.initial(self.utility, self.invocation_id)
            return self._render(replace(current, notice="The menu changed. Review the current choices.")).render()

        selected = selected_info(request.info)
        if request.retv == ROFI_RETV_CUSTOM_INPUT and state.page in {Page.LIST, Page.SAVED}:
            return self._render(replace(state, notice="Select a listed item. Edit the search or press Esc to close.")).render()
        menu = self._action_menu(state)
        if menu:
            chosen = menu.selected(selected)
            if request.retv in (ROFI_RETV_CUSTOM_7, ROFI_RETV_CUSTOM_8, ROFI_RETV_SELECTED):
                if chosen is None:
                    return self._render(replace(state, notice="The selected row no longer matches this menu.")).render()
                if request.retv != ROFI_RETV_SELECTED:
                    direction = 1 if request.retv == ROFI_RETV_CUSTOM_7 else -1
                    return self._render(self._choose(state, menu.cycle(chosen, direction))).render()
                if not chosen.enabled:
                    return self._render(replace(state, notice=chosen.disabled_reason or "Action unavailable.")).render()
                return self._accept(self._choose(state, chosen), selected, shown=chosen)
            if chosen and chosen.enabled:
                state = self._choose(state, chosen)
        if request.retv in (ROFI_RETV_CUSTOM_7, ROFI_RETV_CUSTOM_8):
            return self._cycle(state, selected, 1 if request.retv == ROFI_RETV_CUSTOM_7 else -1)
        if request.retv == ROFI_RETV_CUSTOM_1:
            return self._refresh(state, selected)
        if request.retv == ROFI_RETV_CUSTOM_19:
            return self._poll_pending(state)
        if request.retv == ROFI_RETV_SELECTED:
            return self._accept(state, selected)
        return self._render(replace(state, notice="Unsupported Rofi callback; no operation was run."), selected=selected).render()

    def _refresh_inventory(self) -> InventorySnapshot:
        self._inventory = self.backend.snapshot(self.utility)
        self._lists = PickerInventory.from_snapshot(self._inventory)
        self._targets = {item.ref: item for item in self._inventory.targets}
        self._actions.clear()
        return self._inventory

    def _target(self, ref: TargetRef, *, fresh: bool = False) -> TargetSnapshot | None:
        if not fresh:
            return self._targets.get(ref)
        target, actions = self.backend.inspect_target(ref)
        if target is not None:
            self._targets[ref] = target
            self._actions[ref] = tuple(actions)
        else:
            self._targets.pop(ref, None)
            self._actions.pop(ref, None)
        return target

    def _list_targets(self, page: Page = Page.LIST) -> tuple[TargetSnapshot, ...]:
        if self._inventory is None:
            self._refresh_inventory()
        return self._lists.saved if page == Page.SAVED else self._lists.main

    @staticmethod
    def _neighbors(targets: Sequence[TargetSnapshot], ref: TargetRef) -> tuple[TargetRef | None, TargetRef | None]:
        index = next((i for i, target in enumerate(targets) if target.ref == ref), None)
        if index is None:
            return None, None
        previous = targets[index - 1].ref if index > 0 else None
        following = targets[index + 1].ref if index + 1 < len(targets) else None
        return previous, following

    def _native_actions(self, target: TargetSnapshot) -> tuple[ActionSpec, ...]:
        # A stored profile is independent of the ability to connect through
        # a particular adapter. Other unavailable targets stay read-only.
        native = self._actions.get(target.ref, ())
        if target.availability == Availability.UNAVAILABLE and target.ref.kind == "wifi-profile":
            native = tuple(a for a in native if a.action_id == "forget-network")
        elif target.availability != Availability.AVAILABLE:
            return ()
        return tuple(a for a in native if a.action_id not in FORGET_ACTIONS or a.kind == ActionKind.CONFIRM)

    def _rows_action_set(self, state: UIState, target: TargetSnapshot | None) -> tuple[ActionSpec, ...]:
        if state.page in {Page.LIST, Page.SAVED}:
            return LIST_ACTIONS
        if state.page == Page.TARGET:
            if target is None:
                return (DETAILS, BACK)
            native = self._native_actions(target)
            if self.utility == Utility.AUDIO:
                adjust_ids = {"volume-up", "volume-down", "mute"}
                adjust = any(item.enabled and item.action_id in adjust_ids for item in native)
                actions = [ActionSpec("adjust", "Adjust", ActionKind.NAVIGATE,
                                      description="Change volume or mute", quick=True)] if adjust else []
                actions.extend(item for item in native if item.action_id not in adjust_ids)
                # On transition from a filtered list Rofi can highlight row
                # zero despite new-selection. Give every Audio leaf the same
                # passive first row, including individual devices.
                return (DETAILS, *actions, BACK)
            # The order stays fixed while the highlight moves. Only a known
            # disconnected Bluetooth device can lead with Connect.
            if self._reconnect == (target.ref, target.revision):
                connect = next((a for a in native if a.action_id == "set-device-connection"
                                and a.enabled and a.parameters.get("desired_connected") is True), None)
                if connect:
                    return (connect, DETAILS, *(a for a in native if a is not connect), BACK)
            return (DETAILS, *native, BACK)
        if state.page == Page.ADJUST and target is not None:
            native = self._native_actions(target)
            adjust_ids = {"volume-up", "volume-down", "mute"}
            actions = [item for item in native if item.enabled and item.action_id in adjust_ids]
            actions.append(ActionSpec("back", "Back", ActionKind.BACK))
            return tuple(actions)
        if state.page == Page.PENDING:
            if self.utility == Utility.DISPLAY:
                return (
                    ActionSpec("revert-display", "Revert", ActionKind.OPERATION,
                               description="Restore the previous display setting", quick=True),
                    ActionSpec("keep-display", "Keep change", ActionKind.OPERATION,
                               description="Use this setting for the current session"),
                )
            if state.pending_action == "start-discovery":
                return (ActionSpec("show-results", "Show results now", ActionKind.OPERATION), PENDING_ACTIONS[0])
            if state.pending_action == "pair-device":
                return (PENDING_ACTIONS[0], ActionSpec("cancel-pairing", "Cancel pairing", ActionKind.OPERATION))
            if self.utility == Utility.BLUETOOTH:
                return PENDING_BLUETOOTH_ACTIONS
            if state.pending_action == "connect" and (state.pending_parameters or {}).get("can_cancel_connection"):
                return PENDING_ACTIONS
            return (PENDING_ACTIONS[0],)
        return ()

    def _action_menu(self, state: UIState, actions: tuple[ActionSpec, ...] | None = None) -> ActionMenu | None:
        if state.page not in {Page.TARGET, Page.ADJUST, Page.PENDING} or state.target is None:
            return None
        target = self._target(state.target)
        return ActionMenu(actions or self._rows_action_set(state, target), state.target,
                          target.revision if target else "", state.pending)

    @staticmethod
    def _choose(state: UIState, action: ActionSpec) -> UIState:
        return replace(state, action_id=action.action_id, visible_action_label=action.label,
                       visible_action_parameters=dict(action.parameters),
                       notice=state.notice if state.page == Page.PENDING else "")

    def _active_action(self, state: UIState, target: TargetSnapshot | None) -> tuple[tuple[ActionSpec, ...], UIState]:
        actions = self._rows_action_set(state, target)
        if not actions:
            return actions, replace(state, action_id="")
        current = next((item for item in actions if item.action_id == state.action_id and item.enabled), None)
        if current and current.action_id == "set-device-connection" and target:
            shown = (state.visible_action_parameters or {}).get("device_revision")
            if shown and shown != target.revision:
                current = None
        if current is None:
            selected = next((item for item in actions if item.action_id == "details"), actions[0])
            return actions, replace(
                state,
                action_id=selected.action_id,
                visible_action_label=selected.label,
                visible_action_parameters=dict(selected.parameters),
                notice=state.notice or "The previous action is no longer available; review the current choices.",
            )
        return actions, replace(
            state,
            visible_action_label=current.label,
            visible_action_parameters=dict(current.parameters),
        )

    def _render(
        self,
        state: UIState,
        *,
        initial: bool = False,
        selected: tuple[str, Mapping[str, object]] | None = None,
    ) -> RofiFrame:
        self._resume_state = state
        if state.page in {Page.LIST, Page.SAVED}:
            targets = self._list_targets(state.page)
            rows = [row_for_target(target, self.appearance) for target in targets]
            if state.page == Page.SAVED:
                rows = [replace(row, meta=f"Saved networks {row.meta}") for row in rows]
                rows.append(self._back_row(None, "Return to Network"))
            elif self._lists.saved_search and (index := self._find_index(targets, SAVED)) is not None:
                rows[index] = replace(rows[index], meta=f"{rows[index].meta} {self._lists.saved_search}")
            elif not rows:
                rows = [
                    RofiRow(
                        text="No devices available",
                        display="<b>No devices available</b>\n<span size=\"smaller\">Refresh or close the menu</span>",
                        info={"schema_version": 1, "row": "empty"},
                        meta="no devices available",
                        selectable=False,
                    )
                ]
            if self.advanced_available and state.page == Page.LIST:
                tool = {Utility.NETWORK: "NetworkManager connection editor", Utility.BLUETOOTH: "bluetoothctl in Kitty",
                        Utility.AUDIO: "pavucontrol"}[self.utility]
                rows.append(RofiRow("Advanced settings", f"Advanced settings\n<span size=\"smaller\">Open {tool}</span>",
                                    {"schema_version": 1, "row": "advanced"}, meta=f"{tool} advanced settings recovery"))
            if selected and selected[0] in {"back", "advanced"}:
                index = next((i for i, row in enumerate(rows) if row.info["row"] == selected[0]), None)
            else:
                index = self._find_index(targets, self._selected_target(selected) or state.return_target)
            if index is None:
                index = 0 if targets else None
            actions, state = self._active_action(state, None)
            self._resume_state = state
            context = self._inventory.notice if self._inventory else ""
            if state.page == Page.SAVED:
                context = "Saved Wi-Fi profiles · Open a profile for its current options" if targets else "No saved Wi-Fi profiles"
            if not context:
                noun = "entries" if self.utility == Utility.NETWORK else "devices"
                context = f"{len(targets)} {noun}"
            if "Alt+R" not in context:
                context += " · Alt+R to refresh"
            message = message_for_actions(actions, state.action_id, context, state.notice, self.appearance)
            return RofiFrame(
                prompt=self._prompt(state, suffix="Saved networks" if state.page == Page.SAVED else ""),
                message=message,
                state=state.payload(),
                rows=rows,
                selected_index=index,
                initial=initial,
                filter_rows=True,
            )

        target = self._target(state.target) if state.target else None
        if state.target and target is None and state.page not in {Page.PENDING, Page.AUTH_CONFIRM}:
            # Never leave a stale operation or decision on a vanished target.
            # Keep the opaque ref for Refresh and the return location for Back.
            state = replace(state, page=Page.DETAILS, action_id="back", return_page=state.parent_page or Page.LIST,
                            pending=None, pending_action="", pending_parameters={}, confirmation="",
                            visible_action_label="Back", visible_action_parameters={},
                            notice=state.notice or "Target unavailable. Refresh with Alt+R or return to the list.")
            self._resume_state = state
            return RofiFrame(self._prompt(state), message_for_rows("details", "", state.notice, self.appearance),
                             state.payload(), [self._back_row(state.target, "Return to the list")], selected_index=0)
        if state.page in {Page.TARGET, Page.ADJUST, Page.PENDING}:
            actions, state = self._active_action(state, target)
            menu = self._action_menu(state, actions)
            context = self._context_for(target, state)
            if state.page == Page.PENDING and self._authentication_prompt:
                context += " · " + self._authentication_prompt
            if menu:
                parent = "Saved networks" if state.parent_page == Page.SAVED else self.utility.value.title()
                if state.page == Page.ADJUST and target:
                    parent = target.title
                index = next(i for i, action in enumerate(actions) if action.action_id == state.action_id)
                self._resume_state = state
                return RofiFrame(self._prompt(state, target), menu.message(context, state.notice),
                                 state.payload(), menu.rows(target, parent, self.appearance), selected_index=index)
            rows: list[RofiRow]
            if target is None:
                rows = [self._message_row("Target unavailable", "Refresh the inventory before continuing", selectable=False)]
                state = replace(state, notice=state.notice or "Target is unavailable")
            else:
                rows = [row_for_target(target, self.appearance)]
            message = message_for_actions(actions, state.action_id, context, state.notice, self.appearance)
            self._resume_state = state
            return RofiFrame(
                prompt=self._prompt(state, target),
                message=message,
                state=state.payload(),
                rows=rows,
                selected_index=0 if rows and rows[0].selectable else None,
            )

        if state.page == Page.DETAILS:
            # Every adapter returns the facts with its target. Use exactly the
            # same observation for the header and rows, including after Alt+R.
            facts = target.facts if target else ()
            rows = [self._fact_row(state.target, fact) for fact in facts if state.target]
            if not facts:
                rows.append(self._message_row("No detail facts available", "The native source returned no details", selectable=False))
            rows.append(self._back_row(state.target, "Back to previous view"))
            state = replace(state, action_id="back", visible_action_label="Back", visible_action_parameters={})
            self._resume_state = state
            return RofiFrame(
                prompt=self._prompt(state, target),
                message=message_for_rows(state.page.value, self._context_for(target, state), state.notice, self.appearance),
                state=state.payload(),
                rows=rows,
                selected_index=0 if facts else len(rows) - 1,
            )

        if state.page in {Page.CONFIRM, Page.OPEN_WARNING}:
            return self._render_confirmation(state, target)
        if state.page == Page.AUTH_CONFIRM:
            rows = [RofiRow(label, f"<b>{label}</b>",
                            {**self._choice_identity(state), "decision": decision})
                    for decision, label in (("cancel", "Cancel pairing"), ("confirm", "Confirm matching code / authorize"))]
            self._resume_state = state
            return RofiFrame(prompt=self._prompt(state, target, "Pairing"),
                             message=message_for_rows("pairing confirmation", self._authentication_prompt or "Pairing confirmation expired; cancel and retry.", state.notice, self.appearance),
                             state=state.payload(), rows=rows, selected_index=0)
        if state.page == Page.CONNECT_CHOICE:
            return self._render_persistence_choice(state, target)
        self._resume_state = state
        return RofiFrame(
            prompt=self._prompt(state, target),
            message=message_for_rows(state.page.value, self._context_for(target, state), state.notice or "Unsupported page", self.appearance),
            state=state.payload(),
            rows=[self._back_row(state.target, "Return to previous view")],
            selected_index=0,
        )

    def _choice_identity(self, state: UIState) -> dict[str, object]:
        return {
            "schema_version": 1, "row": "choice", "page": state.page.value,
            "target": state.target.to_json() if state.target else None,
            "action": state.pending_action, "revision": state.pending_revision, "review": self._review_id,
        }

    def _render_confirmation(self, state: UIState, target: TargetSnapshot | None) -> RofiFrame:
        identity = self._choice_identity(state)
        cancel = RofiRow(
            text="Cancel",
            display="<b>Cancel</b>\n<span size=\"smaller\">Return without changing anything</span>",
            info={**identity, "decision": "cancel"},
            meta=_clean(f"Cancel {target.title if target else ''} {state.confirmation}"),
        )
        confirm_label = self._confirmation_label(state, target)
        detail = state.confirmation or "Confirm this operation"
        if state.pending_action == "forget-network":
            detail = f"Profile UUID · {state.pending_parameters['profile_uuid']}"
        elif state.pending_action == "forget-device" and target:
            detail = f"{state.pending_parameters['device_address']} · {target.state['adapter']}"
        elif state.pending_action == "set-default":
            other = "output" if state.pending_parameters["direction"] == "input" else "input"
            detail = f"Leave the default {other} unchanged"
        if state.page == Page.OPEN_WARNING:
            confirm_label = "Switch to unsecured Wi-Fi" if state.pending_parameters.get("replace_fingerprint") else "Continue with unsecured Wi-Fi"
        confirm = RofiRow(
            text=_clean(confirm_label, limit=512),
            display=f"<b>{_escape(confirm_label, limit=512)}</b>\n<span size=\"smaller\">{_escape(detail)}</span>",
            info={**identity, "decision": "confirm"},
            meta=_clean(f"{confirm_label} {target.title if target else ''} {state.confirmation}"),
        )
        context = state.confirmation or "Confirm this exact operation?"
        self._resume_state = state
        return RofiFrame(
            prompt=self._prompt(state, target, "Confirm"),
            message=message_for_rows("confirmation", context, state.notice, self.appearance),
            state=state.payload(),
            rows=[cancel, confirm],
            selected_index=0,
        )

    def _render_persistence_choice(self, state: UIState, target: TargetSnapshot | None) -> RofiFrame:
        choices = [
            ("cancel", "Cancel", "Return without submitting a connection"),
            ("remember", "Connect and remember", "Save for this user and enable autoconnect for the new profile"),
            ("once", "Connect once", "Use a volatile profile without autoconnect"),
        ]
        rows = [
            RofiRow(
                text=label,
                display=f"<b>{_escape(label)}</b>\n<span size=\"smaller\">{_escape(detail)}</span>",
                info={**self._choice_identity(state), "persistence": key},
                meta=_clean(f"{label} {detail} {target.title if target else ''}"),
            )
            for key, label, detail in choices
        ]
        self._resume_state = state
        return RofiFrame(
            prompt=self._prompt(state, target, "Connect"),
            message=message_for_rows("connection choice", f"{target.title if target else 'Network'} · choose persistence before submission", state.notice, self.appearance),
            state=state.payload(),
            rows=rows,
            selected_index=0,
        )

    def _opening_action(self, listed: TargetSnapshot, target: TargetSnapshot) -> str:
        """Only offer a second-Enter reconnect for the unchanged, familiar device."""
        state = target.state
        if (self.utility == Utility.BLUETOOTH and target.ref.kind == "bluetooth-device"
                and target.ref == listed.ref and target.revision == listed.revision
                and target.availability == Availability.AVAILABLE
                and state.get("powered") is True and state.get("connected") is False
                and state.get("paired") is True and state.get("trusted") is True
                and state.get("unique_name") is True and state.get("address") not in {None, "", "Unknown"}):
            for action in self._actions[target.ref]:
                if (action.action_id == "set-device-connection" and action.enabled
                        and action.kind == ActionKind.OPERATION and action.parameters.get("desired_connected") is True
                        and action.parameters.get("device_revision") == target.revision):
                    return action.action_id
        return "details"

    def _accept(self, state: UIState, selected: tuple[str, Mapping[str, object]] | None,
                *, shown: ActionSpec | None = None) -> str | None:
        if state.page in {Page.LIST, Page.SAVED}:
            if state.page == Page.SAVED and selected and selected[0] == "back":
                return self._return_to_parent(replace(state, return_target=SAVED, notice=""))
            if state.page == Page.LIST and selected and selected[0] == "advanced" and self.advanced_available:
                if state.action_id == "details":
                    return self._render(replace(state, notice="Open launches the native editor or recovery tool."),
                                        selected=selected).render()
                self.launch_advanced = True
                return None
            entry = self._selected_target(selected)
            targets = self._list_targets(state.page)
            index = self._find_index(targets, entry)
            if entry is None or index is None:
                return self._render(replace(state, notice="Select a listed device or connection first.")).render()
            if entry == SAVED:
                return self._render(replace(state, page=Page.SAVED, return_target=None, notice="",
                                            return_previous=None, return_next=None)).render()
            ref = self._lists.discovery.get(entry, entry)
            target = self._target(ref, fresh=True)
            if target is None:
                return self._reload_list(replace(state, notice="That item disappeared. The list was refreshed."), selected)
            previous, following = self._neighbors(targets, entry)
            state = replace(state, target=ref, parent_page=state.page, return_target=entry,
                            return_previous=previous, return_next=following, notice="")
            if state.action_id == "details":
                return self._render(replace(state, page=Page.DETAILS, return_page=state.page)).render()
            if self.utility == Utility.SYSTEM:
                if target.availability != Availability.AVAILABLE:
                    return self._render(replace(state, notice=target.summary), selected=selected).render()
                self.launch_control = ref.stable_id
                return None
            state = replace(state, page=Page.TARGET, return_page=None, action_id=self._opening_action(targets[index], target))
            self._reconnect = (ref, target.revision) if state.action_id == "set-device-connection" else None
            if entry in self._lists.discovery:
                action = next((a for a in self._actions[ref] if a.action_id == "start-discovery" and a.enabled), None)
                if not action or target.state.get("powered") is not True:
                    return self._render(replace(state, notice="This adapter cannot search right now.")).render()
                return self._submit(state, action, target.revision)
            return self._render(state).render()

        if state.page in {Page.TARGET, Page.ADJUST}:
            ref = state.target if shown else self._selected_target(selected)
            if state.target is None or ref != state.target:
                return self._render(replace(state, notice="Pinned target identity did not match the selected row; no action was run."), selected=selected).render()
            if state.action_id == "back":
                if state.page == Page.ADJUST:
                    return self._return_from_adjust(state)
                return self._return_to_parent(state)
            if state.action_id == "details":
                self._target(ref, fresh=True)
                return self._render(replace(state, page=Page.DETAILS, return_page=state.page, action_id="back", notice=""), selected=selected).render()
            if state.action_id == "adjust" and state.page == Page.TARGET and self.utility == Utility.AUDIO:
                current = self._target(ref, fresh=True)
                adjust = replace(state, page=Page.ADJUST, return_page=Page.TARGET, notice="")
                options = self._rows_action_set(adjust, current)
                if not options or options[0].action_id == "back":
                    return self._render(replace(state, action_id="details", notice="Audio adjustments unavailable.")).render()
                return self._render(self._choose(adjust, options[0]), selected=selected).render()
            # The backend computes relative steps from freshly read channels
            # immediately before writing. Avoid reading the same device twice.
            relative = (self.utility == Utility.AUDIO and state.page == Page.ADJUST
                        and state.action_id in {"volume-up", "volume-down"})
            action = shown if relative and shown else self._fresh_action(state)
            if action is None:
                return self._render(replace(state, action_id="details" if shown else state.action_id,
                                            notice="The selected operation changed or is unavailable. Review the refreshed action labels.")).render()
            if not action.enabled:
                return self._render(
                    replace(state, notice=action.disabled_reason or f"{action.label} is unavailable; no operation was run."),
                    selected=selected,
                ).render()
            target = self._target(ref)
            if target is None:
                return self._render(replace(state, notice="Pinned target is no longer available.")).render()
            # Relative audio steps deliberately use the most recent volume.
            # Absolute mute, routing and profile choices retain the shown state.
            if shown and (action != shown or not selected
                          or (not relative and target.revision != selected[1].get("revision"))):
                return self._render(replace(state, action_id="back" if state.page == Page.ADJUST else "details",
                                            notice="Observed state changed. Review the updated action before continuing.")).render()
            if action.label != state.visible_action_label or dict(action.parameters) != dict(state.visible_action_parameters or {}):
                return self._render(replace(state, notice="Observed state changed. Review the updated action before continuing."), selected=selected).render()
            connect = action.action_id == "connect"
            unsecured = connect and target.state.get("security") == "open"
            if unsecured or action.kind == ActionKind.CONFIRM or (connect and self._requires_persistence_choice(ref)):
                # Cancel and reopen can produce identical target and action
                # data. A choice from the previous review still has to expire.
                self._review_id = uuid.uuid4().hex
                decision = replace(state, return_page=state.page, pending_action=action.action_id,
                                   pending_parameters=dict(action.parameters), pending_revision=target.revision, notice="")
                if unsecured:
                    adapter = target.state.get("interface") or target.state.get("adapter") or "the selected adapter"
                    name = target.title.removesuffix(f" · {adapter}")[:160]
                    context = action.confirmation or f"‘{name}’ on {adapter} is unsecured Wi-Fi."
                    decision = replace(decision, page=Page.OPEN_WARNING,
                                       confirmation=f"{context} This network does not encrypt wireless traffic.")
                elif action.kind == ActionKind.CONFIRM:
                    decision = replace(decision, page=Page.CONFIRM,
                                       confirmation=action.confirmation or f"Confirm {action.label.lower()}?")
                else:
                    decision = replace(decision, page=Page.CONNECT_CHOICE, action_id="cancel", confirmation="")
                return self._render(decision).render()
            return self._submit(state, action, target.revision)

        if state.page == Page.DETAILS:
            row = selected[0] if selected else None
            if row in {"back", "fact"}:
                return self._return_to_parent(state)
            return self._render(replace(state, notice="Press Enter to return."), selected=selected).render()

        row_info = selected[1] if selected and selected[0] == "choice" else {}
        if state.page in {Page.AUTH_CONFIRM, Page.CONFIRM, Page.OPEN_WARNING, Page.CONNECT_CHOICE}:
            if (not state.target or not self._review_id
                    or any(row_info.get(key) != value for key, value in self._choice_identity(state).items())):
                return self._render(replace(state, notice="That choice belongs to a different confirmation.")).render()

        if state.page == Page.AUTH_CONFIRM:
            if state.pending is None or row_info.get("decision") not in {"confirm", "cancel"}:
                return self._render(state).render()
            self._authentication_prompt = ""
            result = self.backend.respond_confirmation(state.pending, row_info["decision"] == "confirm")
            return self._handle_operation_result(state, result, state.pending_action)

        if state.page in {Page.CONFIRM, Page.OPEN_WARNING}:
            if row_info.get("decision") == "cancel":
                return self._return_to_parent(replace(state, action_id=state.pending_action, notice="Cancelled; no change was submitted."))
            if row_info.get("decision") == "confirm":
                action = self._reviewed_action(state)
                if action is None:
                    return self._changed_decision(state)
                if action.action_id == "connect" and self._requires_persistence_choice(state.target):
                    return self._render(replace(state, page=Page.CONNECT_CHOICE, action_id="cancel", notice="")).render()
                return self._submit(state, action, state.pending_revision)
            return self._render(replace(state, notice="Choose Cancel or the named confirmation row."), selected=selected).render()

        if state.page == Page.CONNECT_CHOICE:
            persistence = row_info.get("persistence")
            if persistence == "cancel":
                return self._return_to_parent(replace(state, action_id="connect", notice="Cancelled; no connection was submitted."))
            if persistence in {"remember", "once"}:
                action = self._reviewed_action(state)
                if action is None or action.action_id != "connect" or not self._requires_persistence_choice(state.target):
                    return self._return_to_parent(replace(state, notice="The connection changed. Review the current network before connecting."))
                parameters = dict(action.parameters)
                parameters.pop("persistence_choice_required", None)
                parameters["persistence"] = str(persistence)
                return self._submit(state, replace(action, parameters=parameters), state.pending_revision)
            return self._render(replace(state, notice="Choose remember, once, or Cancel."), selected=selected).render()

        if state.page == Page.PENDING:
            if self.utility == Utility.DISPLAY and state.pending:
                result = self.backend.finish_preview(state.pending, state.action_id == "keep-display")
                return self._handle_pending_result(state, result)
            if state.action_id == "close-menu":
                return None
            if state.action_id in {"cancel-connection", "stop-waiting", "cancel-pairing", "show-results"}:
                if state.pending is None:
                    return self._render(replace(state, notice="No owned pending request is available to cancel."), selected=selected).render()
                return self._handle_pending_result(state, self.backend.cancel(state.pending))
            return self._render(replace(state, notice="Choose Close menu or the pending operation action."), selected=selected).render()

        return self._render(replace(state, notice="No action is available on this page."), selected=selected).render()

    def _submit(self, state: UIState, action: ActionSpec, revision: str) -> str:
        if state.target is None:
            return self._render(replace(state, notice="No pinned target is available." )).render()
        # A restarted Rofi may initially focus row zero. The two-Enter
        # shortcut expires on submission, even when the request fails.
        self._reconnect = None
        request = OperationRequest(
            invocation_id=self.invocation_id,
            request_id=str(uuid.uuid4()),
            target=state.target,
            action_id=action.action_id,
            expected_revision=revision,
            parameters=dict(action.parameters),
        )
        return self._handle_operation_result(state, self.backend.execute(request), action.action_id)

    def _provide_credential(self, result: OperationResult) -> OperationResult:
        if result.pending is None:
            return OperationResult(ResultKind.ERROR, "Missing credential request.")
        if result.persistence_required:
            self.backend.cancel(result.pending)
            return OperationResult(ResultKind.ERROR, "Choose how to save the connection before entering a password.")
        raw = self.prompt_secret(result.secret_prompt or "Network password")
        if not raw:
            return self.backend.cancel(result.pending)
        try:
            with io.BytesIO(raw) as stream:
                try:
                    return self.backend.provide_secret(result.pending, stream)
                finally:
                    with stream.getbuffer() as view:
                        view[:] = b"\x00" * len(view)
        finally:
            raw[:] = b"\x00" * len(raw)

    def _handle_operation_result(self, state: UIState, result: OperationResult, action_id: str) -> str:
        if result.kind == ResultKind.NEEDS_SECRET:
            result = self._provide_credential(result)
        self._authentication_prompt = result.confirmation_prompt or result.display_prompt
        if result.target:
            self._targets[result.target.ref] = result.target
            self._actions.pop(result.target.ref, None)
        if result.kind in {ResultKind.PENDING, ResultKind.NEEDS_CONFIRMATION}:
            if result.pending is None:
                return self._render(replace(state, notice="Pending result has no owned request handle." )).render()
            if result.kind == ResultKind.NEEDS_CONFIRMATION:
                # A new BlueZ challenge can share the same pending handle.
                # Never use its displayed code as a callback identifier.
                self._review_id = uuid.uuid4().hex
            return_page = self._operation_return_page(state)
            return self._render(
                replace(
                    state,
                    page=Page.AUTH_CONFIRM if result.kind == ResultKind.NEEDS_CONFIRMATION else Page.PENDING,
                    return_page=return_page,
                    pending=result.pending,
                    pending_action=action_id,
                    pending_parameters={"can_cancel_connection": result.can_cancel_connection},
                    pending_revision=result.target.revision if result.target else "",
                    confirmation="",
                    pending_polls=0,
                    action_id=("revert-display" if self.utility == Utility.DISPLAY else
                               "show-results" if action_id == "start-discovery" else "close-menu"),
                    notice="" if result.kind == ResultKind.NEEDS_CONFIRMATION else result.message,
                )
            ).render()
        if action_id in {"start-discovery", "rescan"} and result.kind == ResultKind.COMPLETE:
            return self._return_to_parent(replace(
                state, return_page=Page.LIST, notice=result.message,
                return_target=result.target.ref if result.target else state.return_target,
            ))
        if action_id in FORGET_ACTIONS and result.kind == ResultKind.COMPLETE:
            # A query for the removed item can hide the whole remaining list.
            # Rofi retains its query across script pages, so ask the controller
            # for a fresh process only after the backend verified removal.
            self.reset_filter = True
            return self._return_to_parent(replace(state, page=Page.TARGET, notice=result.message))
        if action_id == "pair-device" and result.kind == ResultKind.COMPLETE and result.target:
            # BlueZ may resolve a random address to a new identity after pairing.
            state = replace(state, target=result.target.ref, return_target=result.target.ref)
        if result.target and result.target.ref == state.target and result.actions is not None:
            self._actions[state.target] = result.actions
        elif state.target:
            self._target(state.target, fresh=True)
        page = self._operation_return_page(state)
        if page == Page.ADJUST and result.kind != ResultKind.COMPLETE:
            action_id = "back"
        if (page == Page.TARGET
                and (result.kind != ResultKind.COMPLETE or action_id not in {"brightness-up", "brightness-down"})):
            # Repeating Enter after an operation must not reverse it or retry it.
            action_id = "details"
        return self._render(replace(
            state, page=page, return_page=None if page == Page.TARGET else state.return_page,
            pending=None, pending_action="", pending_parameters={}, pending_revision="", confirmation="",
            action_id=action_id, notice=result.message,
        )).render()

    def _handle_pending_result(self, state: UIState, result: OperationResult) -> str:
        if result.kind != ResultKind.PENDING:
            return self._handle_operation_result(state, result, state.pending_action)
        self._authentication_prompt = result.display_prompt
        polls = min(MAX_PENDING_POLLS, state.pending_polls + 1)
        notice = result.message or "Still in progress."
        if polls == MAX_PENDING_POLLS:
            notice = "Status unknown after the bounded observation window. Reopen to read current state."
        return self._render(replace(state, pending_polls=polls, notice=notice,
                                    pending_parameters={"can_cancel_connection": result.can_cancel_connection})).render()

    def _poll_pending(self, state: UIState) -> str:
        if state.page != Page.PENDING or state.pending is None:
            return self._render(state).render()
        if state.pending_polls >= MAX_PENDING_POLLS:
            return self._render(replace(state, notice="Status unknown after the bounded observation window. Reopen to read current state." )).render()
        result = self.backend.refresh(state.pending)
        if result.target:
            self._targets[result.target.ref] = result.target
        return self._handle_pending_result(state, result)

    @staticmethod
    def _operation_return_page(state: UIState) -> Page:
        if state.page in {Page.PENDING, Page.AUTH_CONFIRM}:
            return state.return_page or state.parent_page or Page.TARGET
        if state.page in {Page.CONFIRM, Page.OPEN_WARNING, Page.CONNECT_CHOICE}:
            return state.return_page or Page.TARGET
        if state.page in {Page.TARGET, Page.ADJUST}:
            return state.page
        return state.return_page or Page.TARGET

    def _changed_decision(self, state: UIState) -> str:
        notice = ("State changed. Nothing was forgotten." if state.pending_action in FORGET_ACTIONS
                  else "State changed. Review the updated action.")
        return self._return_to_parent(replace(state, pending_action="details", notice=notice))

    def _refresh(self, state: UIState, selected: tuple[str, Mapping[str, object]] | None) -> str:
        if state.page == Page.PENDING:
            return self._poll_pending(state)
        if state.page == Page.AUTH_CONFIRM and state.pending:
            return self._handle_operation_result(state, self.backend.refresh(state.pending), state.pending_action)
        if state.page in {Page.CONFIRM, Page.OPEN_WARNING, Page.CONNECT_CHOICE}:
            if not self._reviewed_action(state):
                return self._changed_decision(state)
            return self._render(replace(state, notice="Target state refreshed.")).render()
        if state.page in {Page.LIST, Page.SAVED}:
            return self._reload_list(replace(state, notice=""), selected, refresh=True)
        if state.target is not None:
            previous = self._target(state.target)
            if self.utility == Utility.SYSTEM:
                self._refresh_inventory()
            target = self._target(state.target, fresh=True)
            if target is not None:
                notice = self._scan_selected_adapter(target.ref) if state.page == Page.TARGET else ""
                if notice:
                    target = self._target(target.ref, fresh=True)
                changed = previous and target and previous.revision != target.revision
                if state.page == Page.TARGET and (state.action_id in FORGET_ACTIONS or changed):
                    self._reconnect = None
                    state = replace(state, action_id="details")
                state = replace(state, notice=notice or "Target state refreshed.")
            else:
                state = replace(state, notice="Pinned target is unavailable; return to the list to choose another.")
        return self._render(state, selected=selected).render()

    def _scan_selected_adapter(self, selected: TargetRef | None) -> str:
        """Alt+R requests one bounded scan for the selected Wi-Fi interface.

        Keep the editable frame usable; no polling timer is admitted here.
        NetworkManager's backend coalesces/throttles repeated scan requests.
        """
        if self.utility != Utility.NETWORK or selected is None:
            return ""
        target = self._target(selected)
        device_path = target.state.get("device_path") if target else None
        if not device_path:
            return ""
        inventory = self._inventory or self._refresh_inventory()
        device = next((item for item in inventory.targets if item.ref.kind == "wifi-device"
                       and item.state.get("device_path") == device_path), None)
        if device is None:
            return ""
        pending = self._wifi_scans.pop(device.ref, None)
        if pending:
            result = self.backend.refresh(pending)
        else:
            action = next((item for item in self.backend.actions(device.ref)
                           if item.action_id == "rescan" and item.enabled), None)
            if action is None:
                return ""
            result = self.backend.execute(OperationRequest(self.invocation_id, str(uuid.uuid4()), device.ref,
                                                           action.action_id, device.revision, action.parameters))
        if result.kind == ResultKind.PENDING and result.pending:
            self._wifi_scans[device.ref] = result.pending
            return f"{result.message} Alt+R to check results."
        return result.message or "Scan requested for the selected Wi-Fi adapter; refresh to read results."

    def _cycle(
        self,
        state: UIState,
        selected: tuple[str, Mapping[str, object]] | None,
        direction: int,
    ) -> str:
        if state.page in {Page.DETAILS, Page.CONFIRM, Page.OPEN_WARNING, Page.AUTH_CONFIRM, Page.CONNECT_CHOICE}:
            frame = self._render(state)
            if selected:
                index = next((i for i, row in enumerate(frame.rows) if row.info == selected[1]), frame.selected_index)
                frame = replace(frame, selected_index=index)
            return frame.render()
        target = self._target(state.target) if state.target else None
        actions, state = self._active_action(state, target)
        if len(actions) < 2:
            return self._render(state, selected=selected).render()
        index = next((i for i, action in enumerate(actions) if action.action_id == state.action_id), 0)
        index = (index + direction) % len(actions)
        action = actions[index]
        state = replace(
            state,
            action_id=action.action_id,
            visible_action_label=action.label,
            visible_action_parameters=dict(action.parameters),
            notice="",
        )
        return self._render(state, selected=selected).render()

    def _fresh_action(self, state: UIState) -> ActionSpec | None:
        if state.target is None:
            return None
        target = self._target(state.target, fresh=True)
        if target is None:
            return None
        actions = self._rows_action_set(state, target)
        return next((action for action in actions if action.action_id == state.action_id), None)

    def _reviewed_action(self, state: UIState) -> ActionSpec | None:
        """Keep the original intent through confirmation and persistence choice."""
        target = self._target(state.target, fresh=True) if state.target else None
        if not target or target.revision != state.pending_revision:
            return None
        if state.page == Page.OPEN_WARNING and target.state.get("security") != "open":
            return None
        return next((action for action in self._native_actions(target)
                     if action.enabled and action.action_id == state.pending_action
                     and (state.page != Page.CONFIRM or action.kind == ActionKind.CONFIRM)
                     and action.parameters == state.pending_parameters), None)

    def _requires_persistence_choice(self, ref: TargetRef | None) -> bool:
        if ref is None:
            return False
        target = self._target(ref)
        return bool(target and (target.state.get("saved") is False or target.state.get("new_wifi") is True))

    def _return_to_parent(self, state: UIState) -> str:
        state = replace(state, pending=None, pending_parameters={}, pending_revision="", confirmation="", pending_polls=0)
        if state.page == Page.TARGET:
            parent = state.parent_page or Page.LIST
        else:
            parent = state.return_page or state.parent_page or Page.LIST
        if parent in {Page.TARGET, Page.ADJUST} and state.target is not None:
            self._target(state.target, fresh=True)
            if state.page in {Page.CONFIRM, Page.OPEN_WARNING, Page.AUTH_CONFIRM, Page.CONNECT_CHOICE, Page.PENDING}:
                action_id = state.pending_action or state.action_id
                if action_id in FORGET_ACTIONS:
                    action_id = "details"
            elif state.page == Page.DETAILS:
                action_id = "details" if parent == Page.TARGET else "volume-up"
            elif state.page == Page.ADJUST:
                action_id = "adjust"
            else:
                action_id = state.action_id
            return self._render(
                replace(
                    state,
                    page=parent,
                    parent_page=state.parent_page,
                    return_page=None if parent == Page.TARGET else state.return_page,
                    action_id=action_id,
                    pending_action="",
                    notice=state.notice,
                )
            ).render()
        return self._reload_list(replace(
            state,
            page=parent,
            action_id="open",
            target=None,
            parent_page=None,
            return_page=None,
            pending_action="",
        ))

    def _reload_list(
        self,
        state: UIState,
        selected: tuple[str, Mapping[str, object]] | None = None,
        *,
        refresh: bool = False,
    ) -> str:
        """Restore the selected identity or a surviving neighbor after a new observation."""
        ref = self._selected_target(selected)
        if ref:
            previous, following = self._neighbors(self._list_targets(state.page), ref)
            state = replace(state, return_target=ref, return_previous=previous, return_next=following)
        self._refresh_inventory()
        if self.reset_filter and state.page == Page.SAVED and not self._lists.saved:
            state = replace(state, page=Page.LIST)
        scan = self._scan_selected_adapter(ref) if refresh else ""
        if scan:
            self._refresh_inventory()
        notice = scan or state.notice
        if selected and selected[0] in {"back", "advanced"}:
            return self._render(replace(state, notice=notice or "Inventory refreshed."), selected=selected).render()
        targets = self._list_targets(state.page)
        available = {item.ref for item in targets}
        focus = state.return_target
        if focus is not None and focus not in available:
            # A second Enter on an automatic fallback must not start discovery.
            available.difference_update(self._lists.discovery)
            focus = next((r for r in (state.return_next, state.return_previous) if r in available), None)
            if focus is None:
                focus = next((t.ref for t in targets if t.ref in available), None)
            notice = notice or "The selected item disappeared. Review the updated list."
        if refresh and not notice:
            notice = "Inventory refreshed."
        return self._render(replace(state, return_target=focus, notice=notice)).render()

    def _return_from_adjust(self, state: UIState) -> str:
        if state.target is None:
            return self._return_to_parent(state)
        target = self._target(state.target, fresh=True)
        if target is None:
            return self._render(replace(state, notice="Pinned audio target is unavailable; no change was made." )).render()
        return self._render(replace(state, page=Page.TARGET, return_page=None, action_id="adjust", notice="")).render()

    def _selected_target(self, selected: tuple[str, Mapping[str, object]] | None) -> TargetRef | None:
        if selected is None or selected[0] != "target":
            return None
        ref = selected[1].get("ref")
        try:
            return TargetRef.from_json(ref)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _find_index(targets: Sequence[TargetSnapshot], ref: TargetRef | None) -> int | None:
        if ref is None:
            return None
        return next((index for index, target in enumerate(targets) if target.ref == ref), None)

    def _fact_row(self, ref: TargetRef, fact: DetailFact) -> RofiRow:
        return RofiRow(
            text=_clean(fact.label, limit=256),
            display=f"<b>{_escape(fact.label, limit=256)}</b>\n<span size=\"smaller\">{_escape(fact.value)}</span>",
            info={"schema_version": 1, "row": "fact", "target": ref.to_json(), "fact": fact.label},
            meta=_clean(fact.label + " " + fact.value),
        )

    def _back_row(self, ref: TargetRef | None, detail: str) -> RofiRow:
        return RofiRow(
            text="Back",
            display=f"<b>Back</b>\n<span size=\"smaller\">{_escape(detail)}</span>",
            info={"schema_version": 1, "row": "back", "target": ref.to_json() if ref else None},
            meta=_clean(f"Back {detail}"),
        )

    @staticmethod
    def _message_row(title: str, detail: str, *, selectable: bool) -> RofiRow:
        return RofiRow(
            text=_clean(title, limit=256),
            display=f"<b>{_escape(title, limit=256)}</b>\n<span size=\"smaller\">{_escape(detail)}</span>",
            info={"schema_version": 1, "row": "status"},
            meta=_clean(title + " " + detail),
            selectable=selectable,
        )

    def _context_for(self, target: TargetSnapshot | None, state: UIState) -> str:
        if state.page == Page.PENDING:
            return state.notice or "Request submitted; status is still pending."
        if target is None:
            return "Target state is unavailable"
        context = " · ".join(dict.fromkeys(term for term in (*target.status.split(" · "), *target.summary.split(" · ")) if term))
        if self.utility == Utility.BLUETOOTH and state.page == Page.TARGET:
            address = target.state.get("address")
            if address and str(address) not in _clean(target.title, limit=MAX_PROMPT_NAME):
                context += f" · {address}"
        if self.utility == Utility.NETWORK and target.state.get("security") == "advanced" and not target.active:
            hint = "Open nm-connection-editor from Advanced settings" if self.advanced_available else "Requires nm-connection-editor"
            context += f" · {hint}"
        elif target.ref.kind == "wifi-profile" and target.state.get("private_profile") is False:
            editor = "Advanced settings" if self.advanced_available else "nm-connection-editor"
            context += f" · Shared or managed profile. Use {editor} to edit or remove it."
        return context

    def _prompt(self, state: UIState, target: TargetSnapshot | None = None, suffix: str = "") -> str:
        title = self.utility.value.title()
        if target is None and state.target:
            target = self._targets.get(state.target)
        if target:
            # Leave space for the search field and the confirmation suffix.
            title += " › " + _clean(target.title, limit=MAX_PROMPT_NAME)
        if suffix:
            title += " › " + suffix
        return _clean(title, limit=256)

    def _confirmation_label(self, state: UIState, target: TargetSnapshot | None) -> str:
        action = state.pending_action
        if action == "forget-network" and target:
            name = target.title.removesuffix(f" · {state.pending_parameters['profile_uuid']}")
            return f"Forget {name}"
        if action == "forget-device" and target:
            name = target.title
            if target.state.get("unique_name") is False:
                suffix = f" · {state.pending_parameters['device_address']}"
                name = name.removesuffix(suffix + f" · {target.state['adapter']}").removesuffix(suffix)
            return f"Forget {name}"
        if action == "connect" and target:
            return f"Switch to {target.title}"
        if action == "set-default" and target:
            return f"Set default {state.pending_parameters['direction']} to {target.title}"
        if action in {"disconnect", "set-device-connection"} and target:
            adapter = target.state.get("adapter", target.state.get("interface", "adapter unknown"))
            name = target.title.removesuffix(f" · {adapter}")
            return f"Disconnect {name} on {adapter}"
        if action == "pair-device" and target:
            return f"Pair {target.title} on {target.state.get('adapter', 'the selected adapter')}"
        if action == "set-device-trust" and target:
            return f"{'Trust' if dict(state.pending_parameters).get('desired_trusted') else 'Stop trusting'} {target.title}"
        if action == "set-wifi-radio":
            return "Turn off global Wi-Fi radio" if dict(state.pending_parameters).get("desired_on") is False else "Turn on global Wi-Fi radio"
        if action == "set-adapter-power":
            return "Turn off Bluetooth adapter" if dict(state.pending_parameters).get("desired_on") is False else "Turn on Bluetooth adapter"
        return state.visible_action_label or "Confirm operation"
