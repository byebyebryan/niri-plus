import importlib.util
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
import uuid


ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "components/desktop/lib"
sys.path.insert(0, str(LIB))

SPEC = importlib.util.spec_from_file_location("controls_test_appearance", ROOT / "components/appearance/render.py")
appearance_renderer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(appearance_renderer)

from bryan_linux_controls.app import ControlsApp, Page
from bryan_linux_controls.appearance import load_appearance
from bryan_linux_controls.fixture import FixtureBackend
from bryan_linux_controls.model import ActionKind, ActionSpec, OperationResult, PendingRef, ResultKind, TargetRef, Utility
from bryan_linux_controls.rofi import RECORD_SEPARATOR, ScriptRequest


def private_appearance():
    identity = json.loads((ROOT / "design/identity.json").read_text())
    artifacts = appearance_renderer.render(identity)
    directory = tempfile.TemporaryDirectory(prefix="controls-appearance-test-")
    path = Path(directory.name) / "controls-appearance.json"
    path.write_text(artifacts["controls-appearance.json"])
    return directory, load_appearance(path)


def selected_target(ref):
    return {"schema_version": 1, "row": "target", "ref": ref.to_json()}


def callback(app, retv, info=None):
    state = app._resume_state
    data = state.payload() if state is not None else {}
    output = app.handle(ScriptRequest(retv, data, info))
    return output


def initial_app(utility, backend=None, prompt_secret=None):
    directory, appearance = private_appearance()
    backend = backend or FixtureBackend(utility)
    app = ControlsApp(
        utility,
        uuid.uuid4().hex,
        backend,
        appearance,
        prompt_secret=prompt_secret or (lambda _prompt: None),
    )
    callback(app, 0)
    return directory, app, backend


def parse_records(frame):
    """Decode enough of a rendered frame to inspect Rofi's typed row metadata."""
    initial_marker = "\x00delim\x1f\\x1e\n"
    if initial_marker in frame:
        rows = frame.split(initial_marker, 1)[1]
        return [record for record in rows.split(RECORD_SEPARATOR) if "\x00info\x1f" in record]
    return [record for record in frame.split(RECORD_SEPARATOR) if "\x00info\x1f" in record]


def row_info(frame):
    # Rofi row metadata uses field separators and a JSON info value.
    info_rows = []
    for record in parse_records(frame):
        if "\x00" not in record:
            continue
        _, fields = record.split("\x00", 1)
        values = fields.split("\x1f")
        if "info" in values:
            info_rows.append(json.loads(values[values.index("info") + 1]))
    return info_rows


def focused(frame):
    index = int(re.search(r"\x00new-selection\x1f(\d+)", frame)[1])
    return row_info(frame)[index]


def action_row(frame, action_id):
    return next(info for info in row_info(frame) if info.get("action") == action_id)


class ControlsFrontend(unittest.TestCase):
    speaker = TargetRef("bluetooth-device", "bluez:/org/bluez/hci0/dev_11_22_33_44_55_66")
    guest = TargetRef("wifi-profile", "nm:uuid:guest-unavailable")

    def forget_menu(self, utility):
        app, backend = self.make(utility)
        ref, action = self.speaker, "forget-device"
        if utility == Utility.NETWORK:
            ref, action = self.guest, "forget-network"
            callback(app, 1, selected_target(TargetRef("saved-networks", "wifi")))
        return app, backend, ref, action, callback(app, 1, selected_target(ref))

    def test_forget_is_never_a_shortcut_or_a_default_and_binds_confirmation_to_the_item(self):
        for utility in (Utility.BLUETOOTH, Utility.NETWORK):
            with self.subTest(utility=utility):
                app, backend, ref, action, frame = self.forget_menu(utility)
                self.assertNotEqual(focused(frame)["action"], action)
                if utility == Utility.NETWORK:
                    self.assertEqual([r["action"] for r in row_info(frame)], ["details", action, "back"])
                for code in (16, 17):
                    for row in row_info(frame):
                        frame = callback(app, code, row)
                        self.assertNotIn(focused(frame)["action"], {action, "set-device-trust"})
                frame = callback(app, 10, action_row(frame, action))
                self.assertEqual(focused(frame)["action"], "details")
                frame = callback(app, 1, action_row(frame, action))
                self.assertEqual(app._resume_state.page, Page.CONFIRM)
                cancel, confirm = row_info(frame)
                self.assertEqual(focused(frame), cancel)
                self.assertEqual(confirm["action"], action)
                self.assertEqual(confirm["target"], ref.to_json())
                self.assertEqual(confirm["revision"], backend.target(ref).revision)
                self.assertIn("Forget " + backend.target(ref).title, parse_records(frame)[1])
                identity = ("11:22:33:44:55:66 · hci0" if utility == Utility.BLUETOOTH
                            else backend.target(ref).state["uuid"])
                self.assertIn(identity, parse_records(frame)[1])
                self.assertEqual(focused(callback(app, 16, cancel)), cancel)
                self.assertEqual(focused(callback(app, 17, confirm)), confirm)
                for change in ({"action": "disconnect"}, {"target": None}, {"revision": "stale"}):
                    callback(app, 1, {**confirm, **change})
                    self.assertEqual(app._resume_state.page, Page.CONFIRM)
                result = callback(app, 1, cancel)
                self.assertEqual(focused(result)["action"], "details")
                self.assertFalse(app.reset_filter)
                self.assertFalse(backend.events)
                self.assertIsNotNone(backend.target(ref))
                reopened = callback(app, 1, action_row(result, action))
                self.assertNotEqual(row_info(reopened)[1]["review"], confirm["review"])
                expired = callback(app, 1, confirm)
                self.assertEqual(focused(expired)["decision"], "cancel")
                self.assertFalse(backend.events)

    def test_forget_clears_search_only_on_verified_success_and_rejects_old_approval(self):
        for utility in (Utility.BLUETOOTH, Utility.NETWORK):
            with self.subTest(utility=utility):
                app, backend, ref, action, frame = self.forget_menu(utility)
                review = callback(app, 1, action_row(frame, action))
                approve = ScriptRequest(1, app._resume_state.payload(), row_info(review)[1])
                result = app.handle(approve)
                self.assertTrue(app.reset_filter)
                self.assertIn("Forgot", result)
                self.assertEqual(app._resume_state.page, Page.LIST)
                self.assertIsNone(backend.target(ref))
                self.assertFalse(any(row.get("ref") == ref.to_json() for row in row_info(result)))
                self.assertNotEqual(row_info(result)[0]["ref"]["kind"], "find-devices")
                app.handle(approve)
                self.assertEqual(app._resume_state.page, Page.LIST)
                self.assertEqual([(e["target"], e["action"]) for e in backend.events], [(ref.stable_id, action)])

    def test_forget_stale_confirmation_or_failed_verification_never_resets_search_or_retries(self):
        for utility in (Utility.NETWORK, Utility.BLUETOOTH):
            for change in ("connected", "revised", "disappeared", "failed", "unverified"):
                with self.subTest(change=change, utility=utility):
                    app, backend, ref, action, frame = self.forget_menu(utility)
                    review = callback(app, 1, action_row(frame, action))
                    attempts = []

                    def reject(request):
                        attempts.append(request)
                        if change == "unverified":
                            del backend._records[ref]
                        return OperationResult(ResultKind.ERROR, "Could not verify removal.")

                    backend.execute = reject
                    if change == "connected":
                        # No revision bump. Recheck the live action as well as the revision.
                        backend._records[ref].state["connected"] = True
                    elif change == "revised":
                        backend._bump(backend._records[ref])
                    elif change == "disappeared":
                        del backend._records[ref]
                    result = callback(app, 1, row_info(review)[1])
                    self.assertFalse(app.reset_filter)
                    self.assertNotIn("Forgot ", result)
                    if change in {"failed", "unverified"}:
                        self.assertIn("Could not verify removal", result)
                    else:
                        self.assertIn("Nothing was forgotten", result)
                    self.assertEqual(len(attempts), int(change in {"failed", "unverified"}))
                    if app._resume_state.page == Page.TARGET:
                        self.assertEqual(focused(result)["action"], "details")
                        if change == "connected":
                            self.assertIn("Disconnect", result)
                            callback(app, 1, action_row(result, action))
                            self.assertEqual(app._resume_state.page, Page.TARGET)
                            self.assertFalse(attempts)
                    else:
                        self.assertEqual([r["row"] for r in row_info(result)], ["back"])

    def test_forget_keeps_other_saved_profiles_and_escapes_display_text(self):
        from dataclasses import replace
        app, backend = self.make(Utility.NETWORK)
        first = backend._records[self.guest]
        first.title = "<b>Guest & Co.</b>\n\x1e"
        other = TargetRef("wifi-profile", "second-profile")
        backend._records[other] = replace(first, ref=other, state=dict(first.state, uuid=str(uuid.uuid4())))
        callback(app, 10)
        callback(app, 1, selected_target(TargetRef("saved-networks", "wifi")))
        frame = callback(app, 1, selected_target(self.guest))
        review = callback(app, 1, action_row(frame, "forget-network"))
        self.assertIn("Forget &lt;b&gt;Guest &amp; Co.&lt;/b&gt;", parse_records(review)[1])
        self.assertEqual(len(row_info(review)), 2)
        result = callback(app, 1, row_info(review)[1])
        self.assertEqual(app._resume_state.page, Page.SAVED)
        self.assertEqual(focused(result)["ref"], other.to_json())
        self.assertEqual(len(row_info(result)), 2)

    def test_shared_profile_points_to_the_editor_and_a_missing_adapter_never_enables_connect(self):
        app, backend = self.make(Utility.NETWORK)
        backend._records[self.guest].state.update(private_profile=False)
        backend.actions = lambda _ref: (ActionSpec("connect", "Connect", ActionKind.OPERATION),)
        callback(app, 1, selected_target(TargetRef("saved-networks", "wifi")))
        frame = callback(app, 1, selected_target(self.guest))
        self.assertIn("Shared or managed profile", frame)
        self.assertIn("nm-connection-editor", frame)
        self.assertEqual([a["action"] for a in row_info(frame)], ["details", "back"])
        self.assertFalse(backend.events)

    def test_literal_names_are_searchable_and_long_names_leave_room_for_the_confirmation_prompt(self):
        app, backend = self.make(Utility.BLUETOOTH)
        title = "Studio Buds & <Travel> " + "充電ケース " * 30
        backend._records[self.speaker].title = title
        inventory = callback(app, 10)
        record = next(r for r in parse_records(inventory) if self.speaker.stable_id in r)
        label, metadata = record.split("\x00", 1)
        self.assertIn("Studio Buds &amp; &lt;Travel&gt;", label)
        self.assertIn("Studio Buds &amp; &lt;Travel&gt;", metadata)
        self.assertNotIn("&amp;amp;", record)
        opened = callback(app, 1, selected_target(self.speaker))
        confirm = callback(app, 1, action_row(opened, "forget-device"))
        prompt = next(r.split("\x1f")[1] for r in confirm.split(RECORD_SEPARATOR) if r.startswith("\x00prompt"))
        self.assertIn("Studio Buds & <Travel>", prompt)
        self.assertTrue(prompt.endswith("… › Confirm"))
        self.assertIn("11:22:33:44:55:66 · hci0", parse_records(confirm)[1])
        self.assertFalse(backend.events)

    def test_accept_without_a_filtered_match_keeps_the_list_and_runs_nothing(self):
        app, backend = self.make(Utility.NETWORK)
        empty = callback(app, 2)
        self.assertIn("Edit the search", empty)
        self.assertEqual(app._resume_state.page, Page.LIST)
        self.assertFalse(backend.events)

    def test_two_enters_reconnect_a_known_device_and_extra_enter_stays_read_only(self):
        app, backend = self.make(Utility.BLUETOOTH)
        selected = selected_target(self.speaker)
        pinned = callback(app, 1, selected)
        self.assertEqual(focused(pinned)["action"], "set-device-connection")
        self.assertNotIn("[Connect]", pinned, "a second action indicator would drift on arrow movement")
        self.assertFalse(backend.events)
        result = callback(app, 1, focused(pinned))
        self.assertEqual(focused(result)["action"], "details")
        self.assertTrue(backend.target(self.speaker).active)
        self.assertEqual(len(backend.events), 1)
        self.assertEqual(backend.events[0]["action"], "set-device-connection")
        self.assertIs(backend.events[0]["parameters"]["desired_connected"], True)
        details = callback(app, 1, focused(result))
        self.assertEqual(app._resume_state.page, Page.DETAILS)
        self.assertIn("Connected", details)
        self.assertEqual(len(backend.events), 1)

    def test_quick_actions_start_at_the_arrow_highlight_and_skip_infrequent_or_disabled_rows(self):
        app, backend = self.make(Utility.BLUETOOTH)
        original = backend.actions
        backend.actions = lambda ref: (*original(ref),
            ActionSpec("rescan", "Unavailable", ActionKind.OPERATION, enabled=False, disabled_reason="Unavailable"),
        )
        menu = callback(app, 1, selected_target(self.speaker))
        self.assertEqual([r["action"] for r in row_info(menu)],
                         ["set-device-connection", "details", "set-device-trust", "forget-device", "rescan", "back"])
        self.assertIn("\x1fnonselectable\x1ftrue", parse_records(menu)[4])
        self.assertTrue(all("\x1fpermanent\x1ftrue" in row for row in parse_records(menu)))
        for code, start, expected in (
            (16, "set-device-trust", "back"), (17, "back", "details"),
            (16, "back", "set-device-connection"), (17, "set-device-connection", "back"),
            (16, "details", "back"), (10, "set-device-trust", "set-device-trust"),
        ):
            menu = callback(app, code, action_row(menu, start))
            self.assertEqual(focused(menu)["action"], expected)
        callback(app, 1, action_row(menu, "rescan"))
        self.assertFalse(backend.events)
        confirm = callback(app, 1, action_row(menu, "set-device-trust"))
        self.assertEqual(focused(confirm)["decision"], "cancel")
        self.assertEqual(focused(callback(app, 16, row_info(confirm)[1]))["decision"], "confirm")
        self.assertFalse(backend.events)

    def test_pending_rows_are_bound_to_the_current_request(self):
        app, backend = self.make(Utility.BLUETOOTH)
        callback(app, 1, selected_target(self.speaker))
        calls = []
        backend.cancel = lambda handle: calls.append(handle) or OperationResult(ResultKind.CANCELLED)
        for generation in (1, 2):
            handle = PendingRef("attempt", self.speaker, generation)
            pending = app._handle_operation_result(app._resume_state,
                OperationResult(ResultKind.PENDING, "Connecting", backend.target(self.speaker), handle),
                "set-device-connection")
            self.assertEqual([r["action"] for r in row_info(pending)], ["close-menu", "stop-waiting"])
            if generation == 1:
                earlier = action_row(pending, "stop-waiting")
        callback(app, 1, earlier)
        self.assertFalse(calls)
        callback(app, 1, action_row(pending, "stop-waiting"))
        self.assertEqual(calls, [handle])

    def test_only_a_known_unambiguous_disconnected_device_highlights_connect(self):
        for changes in (
            {"paired": False}, {"trusted": False}, {"trusted": None}, {"powered": False},
            {"connected": True}, {"connected": None}, {"unique_name": False}, {"address": "Unknown"},
        ):
            with self.subTest(changes=changes):
                backend = FixtureBackend(Utility.BLUETOOTH)
                backend._records[self.speaker].state.update(changes)
                app, _ = self.make(Utility.BLUETOOTH, backend)
                selected = selected_target(self.speaker)
                opened = callback(app, 1, selected)
                self.assertEqual(focused(opened)["action"], "details")
                callback(app, 1, focused(opened))
                self.assertEqual(app._resume_state.page, Page.DETAILS)
                self.assertFalse(backend.events)

    def test_reconnect_rechecks_the_device_on_open_refresh_and_submit(self):
        for phase in ("open", "refresh", "submit"):
            for changes in ({"trusted": False}, {"unique_name": False}, {"connected": True}):
                with self.subTest(phase=phase, changes=changes):
                    app, backend = self.make(Utility.BLUETOOTH)
                    selected = selected_target(self.speaker)
                    if phase != "open":
                        selected = focused(callback(app, 1, selected))
                        self.assertEqual(selected["action"], "set-device-connection")
                    record = backend._records[self.speaker]
                    record.state.update(changes)
                    backend._bump(record)
                    reviewed = callback(app, 10 if phase == "refresh" else 1, selected)
                    self.assertEqual(focused(reviewed)["action"], "details")
                    callback(app, 1, focused(reviewed))
                    self.assertEqual(app._resume_state.page, Page.DETAILS)
                    self.assertFalse(backend.events)

    def test_details_shortcut_and_failed_reconnect_do_not_leave_an_operation_selected(self):
        app, backend = self.make(Utility.BLUETOOTH)
        selected = selected_target(self.speaker)
        callback(app, 16, selected)
        details = callback(app, 1, selected)
        self.assertEqual(app._resume_state.page, Page.DETAILS)
        callback(app, 1, row_info(details)[-1])
        self.assertFalse(backend.events)
        opened = callback(app, 1, selected)
        self.assertEqual(focused(opened)["action"], "set-device-connection")
        attempts = []
        backend.execute = lambda request: attempts.append(request) or OperationResult(ResultKind.ERROR, "Fixture failed")
        result = callback(app, 1, focused(opened))
        self.assertEqual(focused(result)["action"], "details")
        self.assertEqual(row_info(result)[0]["action"], "details")
        callback(app, 1, focused(result))
        self.assertEqual(len(attempts), 1)

    def test_radio_does_not_highlight_the_reverse_operation_after_a_change(self):
        app, backend = self.make(Utility.NETWORK)
        radio = TargetRef("radio", "nm:radio:wifi")
        menu = callback(app, 1, selected_target(radio))
        review = callback(app, 1, action_row(menu, "set-wifi-radio"))
        result = callback(app, 1, row_info(review)[1])
        self.assertIn("Turn Wi-Fi on", result)
        self.assertEqual(focused(result)["action"], "details")
        callback(app, 1, focused(result))
        self.assertEqual(app._resume_state.page, Page.DETAILS)
        self.assertEqual(len(backend.events), 1)

    def test_saved_networks_are_searchable_and_back_survives_a_filter(self):
        app, backend = self.make(Utility.NETWORK)
        home = callback(app, 0)
        group = next(i for i in row_info(home) if i["ref"]["kind"] == "saved-networks")
        self.assertFalse(any(i["ref"]["stable_id"] == "nm:uuid:guest-unavailable" for i in row_info(home)))
        aggregate = next(row for row in parse_records(home) if row.startswith("Saved networks"))
        self.assertIn("Guest", aggregate.split("\x1fmeta\x1f")[1])
        rows = callback(app, 1, group)
        self.assertEqual(app._resume_state.page, Page.SAVED)
        guest, back = row_info(rows)
        self.assertEqual(guest["ref"]["stable_id"], "nm:uuid:guest-unavailable")
        self.assertEqual(back["row"], "back")
        self.assertIn("\x1fpermanent\x1ftrue", parse_records(rows)[-1])
        self.assertNotIn("\x1fpermanent\x1ftrue", parse_records(rows)[0])
        opened = callback(app, 1, guest)
        self.assertNotIn("connect", [i["action"] for i in row_info(opened)])
        facts = callback(app, 1, focused(opened))
        self.assertEqual(app._resume_state.page, Page.DETAILS)
        opened = callback(app, 1, row_info(facts)[-1])
        back_action = callback(app, 16, focused(opened))
        callback(app, 1, focused(back_action))
        self.assertEqual(app._resume_state.page, Page.SAVED)
        self.assertEqual(app._resume_state.return_target.to_json(), guest["ref"])
        del backend._records[TargetRef.from_json(guest["ref"])]
        empty = callback(app, 10, guest)
        self.assertEqual([info["row"] for info in row_info(empty)], ["back"])
        callback(app, 1, back)
        self.assertEqual(app._resume_state.page, Page.LIST)
        self.assertFalse(backend.events)

    def test_back_and_advanced_keep_focus_through_action_changes_and_refresh(self):
        app, backend = self.make(Utility.NETWORK)
        app.advanced_available = True
        home = callback(app, 0)
        group = next(i for i in row_info(home) if i.get("ref", {}).get("kind") == "saved-networks")
        saved = callback(app, 1, group)
        back = row_info(saved)[-1]
        for code in (16, 17, 10):
            frame = callback(app, code, back)
            self.assertIn("\x00new-selection\x1f1\x1e", frame)
        home = callback(app, 1, back)
        self.assertEqual(app._resume_state.return_target.to_json(), group["ref"])
        advanced = row_info(home)[-1]
        self.assertEqual(advanced["row"], "advanced")
        for code in (16, 1, 17, 10):
            if code == 10:
                del backend._records[TargetRef("access-point", "nm:ap:studio:wlan0:01")]
            frame = callback(app, code, advanced)
            index = row_info(frame).index(advanced)
            self.assertIn(f"\x00new-selection\x1f{index}\x1e", frame)
        self.assertFalse(app.launch_advanced)
        self.assertFalse(backend.events)

    def test_refresh_and_open_restore_a_neighbor_when_the_selected_device_vanishes(self):
        for code in (10, 1):
            with self.subTest(code=code):
                app, backend = self.make(Utility.BLUETOOTH)
                del backend._records[self.speaker]
                frame = callback(app, code, selected_target(self.speaker))
                self.assertIn("disappeared", app._resume_state.notice)
                self.assertEqual(app._resume_state.page, Page.LIST)
                self.assertIn("\x00new-selection\x1f2\x1e", frame)
                self.assertEqual(row_info(frame)[2]["ref"]["kind"], "bluetooth-adapter")
                self.assertFalse(backend.events)

    def test_disappearing_device_does_not_leave_find_devices_selected(self):
        app, backend = self.make(Utility.BLUETOOTH)
        selected = row_info(callback(app, 0))[0]
        for ref in tuple(backend._records):
            if ref.kind == "bluetooth-device":
                del backend._records[ref]
        frame = callback(app, 10, selected)
        adapter, find = row_info(frame)
        self.assertEqual(find["ref"]["kind"], "find-devices")
        self.assertEqual(focused(frame), adapter)
        callback(app, 1, adapter)
        self.assertEqual(app._resume_state.page, Page.TARGET)
        self.assertFalse(backend.events)

    def test_saved_search_does_not_split_a_name_at_the_filter_term_limit(self):
        backend = FixtureBackend(Utility.NETWORK)
        record = backend._records[TargetRef("wifi-profile", "nm:uuid:guest-unavailable")]
        record.title = "a" * 506
        record.filter_terms = ("Train hotspot", "Guest")
        app, _ = self.make(Utility.NETWORK, backend)
        aggregate = next(row for row in parse_records(callback(app, 0)) if row.startswith("Saved networks"))
        self.assertIn("Train hotspot", aggregate.split("\x1fmeta\x1f")[1])
        self.assertNotIn("Train hotspot", aggregate.split("\x1fmeta\x1f")[0])

    def test_an_unsupported_network_names_the_editor_and_only_advertises_an_available_handoff(self):
        backend = FixtureBackend(Utility.NETWORK)
        record = backend._records[TargetRef("wifi-profile", "nm:uuid:guest-unavailable")]
        record.state["security"] = "advanced"
        app, _ = self.make(Utility.NETWORK, backend)
        group = next(i for i in row_info(callback(app, 0)) if i["ref"]["kind"] == "saved-networks")
        guest = row_info(callback(app, 1, group))[0]
        pinned = callback(app, 1, guest)
        self.assertIn("Requires nm-connection-editor", pinned)
        self.assertNotIn("Advanced settings", pinned)
        app.advanced_available = True
        refreshed = callback(app, 10, guest)
        self.assertIn("Open nm-connection-editor from Advanced settings", refreshed)
        self.assertFalse(backend.events)
        self.assertFalse(app.launch_advanced)

    def test_discovery_shortcut_only_starts_from_an_explicit_open_on_a_powered_adapter(self):
        app, backend = self.make(Utility.BLUETOOTH)
        frame = callback(app, 0)
        find = next(i for i in row_info(frame) if i["ref"]["kind"] == "find-devices")
        adapter = TargetRef("bluetooth-adapter", "bluez:/org/bluez/hci0")
        callback(app, 16, find)
        facts = callback(app, 1, find)
        self.assertEqual(app._resume_state.page, Page.DETAILS)
        self.assertEqual(app._resume_state.target, adapter)
        callback(app, 1, row_info(facts)[-1])
        self.assertEqual(app._resume_state.return_target.to_json(), find["ref"])
        self.assertFalse(backend.events)
        callback(app, 1, find)
        self.assertEqual([(e["action"], e["target"]) for e in backend.events],
                         [("start-discovery", adapter.stable_id)])
        self.assertEqual(app._resume_state.page, Page.LIST)
        backend._records[adapter].state["powered"] = False
        changed = callback(app, 1, find)
        self.assertIn("cannot search", changed)
        self.assertEqual(len(backend.events), 1)
        self.assertNotIn("Find devices", callback(app, 10, selected_target(adapter)))

    def test_only_the_inventory_can_be_filtered(self):
        app, backend = self.make(Utility.NETWORK)
        selected = selected_target(TargetRef("access-point", "nm:ap:studio:wlan1:02"))
        permanent = "\x1fpermanent\x1ftrue"

        def assert_visible(frame):
            rows = parse_records(frame)
            self.assertTrue(rows)
            self.assertTrue(all(permanent in row for row in rows))
            self.assertIn("\x00keep-filter\x1ftrue", frame)

        self.assertNotIn(permanent, callback(app, 0))
        frame = callback(app, 1, selected)
        assert_visible(frame)
        details = callback(app, 1, focused(frame))
        assert_visible(details)
        frame = callback(app, 1, next(row for row in row_info(details) if row["row"] == "back"))
        choices = callback(app, 1, action_row(frame, "connect"))
        self.assertEqual([i["persistence"] for i in row_info(choices)], ["cancel", "remember", "once"])
        assert_visible(choices)
        frame = callback(app, 1, row_info(choices)[0])
        self.assertNotIn(permanent, callback(app, 1, action_row(frame, "back")))
        home = selected_target(TargetRef("connection", "nm:uuid:home-001"))
        frame = callback(app, 1, home)
        confirmation = callback(app, 1, action_row(frame, "disconnect"))
        assert_visible(confirmation)
        self.assertEqual([i["decision"] for i in row_info(confirmation)], ["cancel", "confirm"])
        self.assertFalse(backend.events)

    def test_details_refresh_replaces_the_entire_observation(self):
        app, backend = self.make(Utility.NETWORK)
        ref = TargetRef("access-point", "nm:ap:studio:wlan1:02")
        selected = selected_target(ref)
        opened = callback(app, 1, selected)
        self.assertIn("42%", callback(app, 1, focused(opened)))
        record = backend._records[ref]
        record.details["Signal"] = "81%"
        record.state["signal"] = 81
        record.filter_terms = ("wlan1", "wpa3", "81%")
        record.revision += 1
        refreshed = callback(app, 10, selected)
        self.assertIn("81%", refreshed)
        self.assertNotIn("42%", refreshed)
        self.assertEqual(app._resume_state.page, Page.DETAILS)
        del backend._records[ref]
        gone = callback(app, 10, selected)
        self.assertNotIn("81%", gone)
        self.assertIn("unavailable", gone)
        self.assertEqual([i["row"] for i in row_info(gone)], ["back"])

    def test_status_and_actions_use_one_native_observation_per_frame(self):
        from bryan_linux_controls.bluetooth import ADAPTER, BluetoothBackend

        class ChangingPeer:
            reads = 0

            def objects(self):
                self.reads += 1
                return ":fixture.1", {"/org/bluez/hci0": {
                    ADAPTER: {"Alias": "Laptop", "Address": "00:11:22:33:44:55", "Powered": self.reads % 2 == 0},
                }}

            def close(self):
                pass

        peer = ChangingPeer()
        app, _ = self.make(Utility.BLUETOOTH, BluetoothBackend(peer=peer))
        selected = selected_target(app._inventory.targets[0].ref)
        opened = callback(app, 1, selected)
        self.assertIn("Powered on", opened)
        self.assertIn("Turn Bluetooth off", opened)
        self.assertEqual(peer.reads, 2)
        refreshed = callback(app, 10, selected)
        self.assertIn("Powered off", refreshed)
        self.assertIn("Turn Bluetooth on", refreshed)
        self.assertNotIn("Find devices", refreshed)
        self.assertEqual(peer.reads, 3)
        cycled = callback(app, 16, focused(refreshed))
        self.assertEqual(focused(cycled)["action"], "set-adapter-power")
        self.assertEqual(peer.reads, 3, "cycling actions must use the frame already on screen")

    def test_missing_pinned_device_retires_actions_but_back_remains_usable(self):
        app, backend = self.make(Utility.NETWORK)
        ref = TargetRef("connection", "nm:uuid:home-001")
        selected = selected_target(ref)
        opened = callback(app, 1, selected)
        frame = callback(app, 16, focused(opened))
        self.assertEqual(app._resume_state.action_id, "disconnect")
        del backend._records[ref]
        gone = callback(app, 10, focused(frame))
        self.assertNotIn("Disconnect", gone)
        self.assertNotIn(ref, app._targets)
        self.assertNotIn(ref, app._actions)
        self.assertEqual([i["row"] for i in row_info(gone)], ["back"])
        callback(app, 1, row_info(gone)[0])
        self.assertEqual(app._resume_state.page, Page.LIST)
        self.assertFalse(backend.events)

    def test_alt_r_scans_only_the_selected_wifi_adapter_without_leaving_editable_list(self):
        from dataclasses import replace

        backend = FixtureBackend(Utility.NETWORK)
        selected = TargetRef("access-point", "nm:ap:studio:wlan1:02")
        backend._records[selected].state["device_path"] = "/device/wlan1"
        original_snapshot, original_target, original_actions = backend.snapshot, backend.target, backend.actions
        sample = original_target(selected)
        device = replace(sample, ref=TargetRef("wifi-device", "adapter1"), title="wlan1",
                         state={"device_path": "/device/wlan1"})
        backend.snapshot = lambda utility: replace(original_snapshot(utility), targets=original_snapshot(utility).targets + (device,))
        backend.target = lambda ref: device if ref == device.ref else original_target(ref)
        backend.actions = lambda ref: (ActionSpec("rescan", "Rescan", ActionKind.OPERATION),) if ref == device.ref else original_actions(ref)
        requests = []
        pending = PendingRef("scan", device.ref, 1)
        backend.execute = lambda request: requests.append(request) or OperationResult(ResultKind.PENDING, "Scan accepted", device, pending)
        polls = []
        backend.refresh = lambda handle: polls.append(handle) or OperationResult(ResultKind.COMPLETE, "Scan complete", device)
        app, _ = self.make(Utility.NETWORK, backend=backend)
        frame = callback(app, 10, selected_target(selected))
        self.assertEqual([(request.target, request.action_id) for request in requests], [(device.ref, "rescan")])
        self.assertEqual(app._resume_state.page, Page.LIST)
        self.assertIsNone(app._resume_state.pending)
        self.assertIn("Scan accepted", frame)
        self.assertIn("Alt+R to check", frame)
        self.assertIn("Scan complete", callback(app, 10, selected_target(selected)))
        self.assertEqual(polls, [pending])
        self.assertEqual(len(requests), 1)

    def test_discovery_can_finish_early_or_on_its_own_and_returns_to_results(self):
        for early in (True, False):
            with self.subTest(early=early):
                app, backend = self.make(Utility.BLUETOOTH)
                adapter = TargetRef("bluetooth-adapter", "bluez:/org/bluez/hci0")
                found = backend.snapshot(Utility.BLUETOOTH).targets[0]
                pending = PendingRef("discovery", adapter, 1)
                backend.actions = lambda ref: (ActionSpec("start-discovery", "Find devices", ActionKind.OPERATION),)
                backend.execute = lambda request: OperationResult(ResultKind.PENDING, "Searching", backend.target(adapter), pending)
                calls = []
                complete = OperationResult(ResultKind.COMPLETE, "1 found", found)
                backend.refresh = lambda handle: calls.append(("poll", handle)) or complete
                backend.cancel = lambda handle: calls.append(("finish", handle)) or complete
                selected = selected_target(adapter)
                frame = callback(app, 1, selected)
                frame = callback(app, 1, action_row(frame, "start-discovery"))
                self.assertEqual(app._resume_state.page, Page.PENDING)
                self.assertIn("Show results now", frame)
                self.assertNotIn("Cancel connection", frame)
                frame = callback(app, 1, focused(frame)) if early else callback(app, 28)
                self.assertEqual(calls, [("finish" if early else "poll", pending)])
                self.assertEqual(app._resume_state.page, Page.LIST)
                self.assertIsNone(app._resume_state.pending)
                self.assertEqual(app._resume_state.return_target, found.ref)
                self.assertIn("1 found", frame)

    def test_switch_approval_survives_only_an_unchanged_connection_and_choice(self):
        for security in ("open", "wpa-psk"):
            with self.subTest(security=security):
                app, backend = self.make(Utility.NETWORK)
                target = TargetRef("access-point", "nm:ap:studio:wlan1:02")
                backend._records[target].state["security"] = security
                selected = selected_target(target)
                frame = callback(app, 1, selected)
                link = "original"
                backend.actions = lambda ref: (ActionSpec("connect", "Switch network", ActionKind.CONFIRM,
                    {"replace_fingerprint": link, "persistence_choice_required": True},
                    "Switch from Juniper to Studio on wlan1?"),)
                requests = []
                backend.execute = lambda request: requests.append(request) or OperationResult(ResultKind.COMPLETE, "Connected")
                frame = callback(app, 1, action_row(frame, "connect"))
                self.assertEqual(app._resume_state.page, Page.TARGET, "an unexpected switch needs a fresh review")
                self.assertIn("Observed state changed", frame)
                frame = callback(app, 1, action_row(frame, "connect"))
                self.assertIn("Switch from Juniper", frame)
                self.assertEqual(app._resume_state.page, Page.OPEN_WARNING if security == "open" else Page.CONFIRM)
                if security == "open":
                    self.assertIn("does not encrypt", frame)
                choices = row_info(frame)
                self.assertEqual([item["decision"] for item in choices], ["cancel", "confirm"])
                frame = callback(app, 1, choices[1])
                self.assertEqual(app._resume_state.page, Page.CONNECT_CHOICE)
                link = "reconnected"
                frame = callback(app, 1, row_info(frame)[2])
                self.assertEqual(app._resume_state.page, Page.TARGET)
                self.assertFalse(requests)
                frame = callback(app, 1, action_row(frame, "connect"))
                frame = callback(app, 1, row_info(frame)[1])
                callback(app, 1, row_info(frame)[2])
                self.assertEqual([request.parameters for request in requests],
                                 [{"replace_fingerprint": "reconnected", "persistence": "once"}])

    def test_open_wifi_warning_precedes_persistence_and_rechecks_security(self):
        app, backend = self.make(Utility.NETWORK)
        target = TargetRef("access-point", "nm:ap:studio:wlan1:02")
        record = backend._records[target]
        record.state["security"] = "open"
        selected = selected_target(target)
        frame = callback(app, 1, selected)
        frame = callback(app, 1, action_row(frame, "connect"))
        self.assertEqual(app._resume_state.page, Page.OPEN_WARNING)
        self.assertIn("does not encrypt wireless traffic", frame)
        choices = row_info(frame)
        self.assertEqual(choices[0]["decision"], "cancel")
        frame = callback(app, 1, choices[0])
        self.assertFalse(backend.events)
        frame = callback(app, 1, action_row(frame, "connect"))
        confirm = next(info for info in row_info(frame) if info["decision"] == "confirm")
        record.state["security"] = "wpa-psk"
        record.revision += 1
        callback(app, 1, confirm)
        self.assertEqual(app._resume_state.page, Page.TARGET)
        self.assertFalse(backend.events, "Changed open-network approval cannot submit a connection")

    def test_refresh_retires_a_changed_confirmation(self):
        app, backend = self.make(Utility.NETWORK)
        radio = TargetRef("radio", "nm:radio:wifi")
        selected = selected_target(radio)
        frame = callback(app, 1, selected)
        callback(app, 1, action_row(frame, "set-wifi-radio"))
        self.assertEqual(app._resume_state.page, Page.CONFIRM)
        backend._records[radio].state["powered"] = False
        frame = callback(app, 10)
        self.assertEqual(app._resume_state.page, Page.TARGET)
        self.assertIn("Turn Wi-Fi on", frame)
        self.assertNotIn("Turn off the global", frame)
        self.assertFalse(backend.events)

    def test_pairing_confirmation_is_cancel_first_and_authentication_stays_out_of_metadata(self):
        app, backend = self.make(Utility.BLUETOOTH)
        target = backend.snapshot(Utility.BLUETOOTH).targets[0]
        callback(app, 1, selected_target(target.ref))
        pending = PendingRef("owned-pairing", target.ref, 1)
        sample_code = "004219"
        output = app._handle_operation_result(app._resume_state,
            OperationResult(ResultKind.NEEDS_CONFIRMATION, "Confirm pairing", target, pending,
                            confirmation_prompt="Does the device display " + sample_code + "?"), "pair-device")
        self.assertEqual(app._resume_state.page, Page.AUTH_CONFIRM)
        self.assertIn(sample_code, output)
        self.assertNotIn(sample_code, json.dumps(app._resume_state.payload()))
        choices = row_info(output)
        self.assertEqual(choices[0]["decision"], "cancel")
        self.assertNotIn(sample_code, json.dumps(choices))
        responses = []
        backend.respond_confirmation = lambda handle, accepted: responses.append((handle, accepted)) or OperationResult(ResultKind.CANCELLED, "Pairing declined", target)
        callback(app, 1, choices[0])
        self.assertEqual(responses, [(pending, False)])
        self.assertEqual(app._resume_state.page, Page.TARGET)
        self.assertEqual(app._authentication_prompt, "")

    def test_old_pairing_approval_cannot_answer_a_refreshed_challenge(self):
        app, backend = self.make(Utility.BLUETOOTH)
        target = backend.snapshot(Utility.BLUETOOTH).targets[0]
        callback(app, 1, selected_target(target.ref))
        pending = PendingRef("pairing", target.ref, 1)

        def challenge(code):
            return OperationResult(ResultKind.NEEDS_CONFIRMATION, "Confirm pairing", target, pending,
                                   confirmation_prompt="Does the device display " + code + "?")

        first = app._handle_operation_result(app._resume_state, challenge("111111"), "pair-device")
        stale = ScriptRequest(1, app._resume_state.payload(), row_info(first)[1])
        responses = []
        backend.respond_confirmation = lambda handle, accepted: responses.append((handle, accepted)) or OperationResult(
            ResultKind.COMPLETE, "Paired", target)
        backend.refresh = lambda handle: challenge("222222")
        updated = callback(app, 10)
        self.assertIn("222222", updated)
        self.assertNotIn("222222", json.dumps([app._resume_state.payload(), row_info(updated)]))
        rejected = app.handle(stale)
        self.assertFalse(responses)
        self.assertEqual(focused(rejected)["decision"], "cancel")
        self.assertIn("222222", rejected)
        callback(app, 1, row_info(rejected)[1])
        self.assertEqual(responses, [(pending, True)])

    def test_cancel_and_reopen_retires_the_old_wifi_save_choice(self):
        app, backend = self.make(Utility.NETWORK)
        target = TargetRef("access-point", "nm:ap:studio:wlan1:02")
        frame = callback(app, 1, selected_target(target))
        first = callback(app, 1, action_row(frame, "connect"))
        stale = ScriptRequest(1, app._resume_state.payload(), row_info(first)[1])
        frame = callback(app, 1, focused(first))
        callback(app, 1, action_row(frame, "connect"))
        rejected = app.handle(stale)
        self.assertFalse(backend.events)
        self.assertEqual(focused(rejected)["persistence"], "cancel")
        callback(app, 1, row_info(rejected)[2])
        requests = [e for e in backend.events if e["event"] == "execute"]
        self.assertEqual([e["parameters"]["persistence"] for e in requests], ["once"])

    def test_only_a_cancellable_activation_offers_cancel_connection(self):
        app, backend = self.make(Utility.NETWORK)
        target = backend.snapshot(Utility.NETWORK).targets[0]
        callback(app, 1, selected_target(target.ref))
        pending = PendingRef("attempt", target.ref, 1)
        waiting = OperationResult(ResultKind.PENDING, "Requesting", target, pending)
        for action in ("disconnect", "rescan", "set-wifi-radio", "connect"):
            frame = app._handle_operation_result(app._resume_state, waiting, action)
            self.assertIn("Close menu", frame)
            self.assertNotIn("Cancel connection", frame)
        backend.refresh = lambda handle: OperationResult(ResultKind.PENDING, "Connecting", target, handle,
                                                         can_cancel_connection=True)
        self.assertIn("Cancel connection", callback(app, 28))

    def test_pending_failure_returns_to_pinned_target_without_polling_a_dead_handle(self):
        app, backend = self.make(Utility.BLUETOOTH)
        target = backend.snapshot(Utility.BLUETOOTH).targets[0]
        callback(app, 1, selected_target(target.ref))
        app._handle_operation_result(app._resume_state,
            OperationResult(ResultKind.PENDING, "Connecting", target, PendingRef("attempt", target.ref, 1)), "connect")
        output = app._handle_pending_result(app._resume_state, OperationResult(ResultKind.ERROR, "Device removed"))
        self.assertEqual(app._resume_state.page, Page.TARGET)
        self.assertIsNone(app._resume_state.pending)
        self.assertIn("Device removed", output)

    def test_new_rofi_process_negotiates_delimiter_on_every_resumed_page(self):
        from dataclasses import replace

        app, _backend = self.make(Utility.AUDIO)
        for page in (Page.TARGET, Page.ADJUST, Page.PENDING, Page.DETAILS, Page.CONFIRM, Page.CONNECT_CHOICE):
            app._resume_state = replace(app._resume_state, page=page)
            output = app.handle(ScriptRequest(0, {}, None))
            self.assertIn("\x00delim\x1f\\x1e\n", output, page)
            headers = output.split("\x00delim\x1f\\x1e\n", 1)[0]
            self.assertNotIn(RECORD_SEPARATOR, headers, page)

    def make(self, utility, backend=None, prompt_secret=None):
        directory, app, backend = initial_app(utility, backend, prompt_secret)
        self.addCleanup(directory.cleanup)
        self.addCleanup(backend.close)
        return app, backend

    def test_inventory_rows_keep_duplicate_native_ids_and_fixed_action_pair(self):
        app, backend = self.make(Utility.NETWORK)
        frame = callback(app, 0)
        studios = [
            info for info in row_info(frame)
            if info.get("row") == "target" and info["ref"]["stable_id"].startswith("nm:ap:studio:")
        ]
        self.assertEqual(
            {item["ref"]["stable_id"] for item in studios},
            {"nm:ap:studio:wlan0:01", "nm:ap:studio:wlan1:02"},
        )
        actions = app._rows_action_set(app._resume_state, None)
        self.assertEqual([(action.action_id, action.label) for action in actions], [("open", "Open"), ("details", "Details")])
        selected = TargetRef("access-point", "nm:ap:studio:wlan1:02")
        frame = callback(app, 16, selected_target(selected))
        self.assertEqual(app._resume_state.action_id, "details")
        self.assertEqual(app._resume_state.page, Page.LIST)
        self.assertFalse(backend.events, "Tab action cycling must not run backend I/O")
        frame = callback(app, 17, selected_target(selected))
        self.assertEqual(app._resume_state.action_id, "open")
        self.assertFalse(backend.events)
        self.assertIn("Studio", frame)
        self.assertIn("\x00new-selection\x1f2", frame)

    def test_pinned_target_rejects_other_duplicate_row_identity(self):
        app, backend = self.make(Utility.NETWORK)
        target = TargetRef("access-point", "nm:ap:studio:wlan1:02")
        frame = callback(app, 1, selected_target(target))
        self.assertEqual(app._resume_state.page, Page.TARGET)
        other = TargetRef("access-point", "nm:ap:studio:wlan0:01")
        connect = action_row(frame, "connect")
        for row in (selected_target(other), {**connect, "target": other.to_json()},
                    {**connect, "revision": "old"}, {**connect, "action": "invalid"}, None):
            callback(app, 1, row)
            self.assertEqual(app._resume_state.target, target)
            self.assertIn("no longer matches", app._resume_state.notice)
            self.assertFalse(backend.events)

    def test_audio_adjust_repeats_inline_and_mute_keeps_explicit_intent(self):
        app, backend = self.make(Utility.AUDIO)
        target = TargetRef("audio-output", "pw:device:usb-speakers:71")
        frame = callback(app, 1, selected_target(target))
        self.assertEqual(app._resume_state.page, Page.TARGET)
        self.assertEqual([r["action"] for r in row_info(frame)], ["details", "adjust", "back"])
        self.assertEqual(focused(frame)["action"], "details")
        frame = callback(app, 16, focused(frame))
        self.assertEqual(app._resume_state.action_id, "adjust")
        frame = callback(app, 1, focused(frame))
        self.assertEqual(app._resume_state.page, Page.ADJUST)
        self.assertEqual([r["action"] for r in row_info(frame)], ["volume-up", "volume-down", "mute", "back"])
        for expected in (50, 55, 60):
            frame = callback(app, 1, focused(frame))
            self.assertEqual(app._resume_state.action_id, "volume-up")
            self.assertEqual(app._targets[target].state["volume_percent"], expected)
        self.assertIn("60%", frame)
        for _ in range(2):
            frame = callback(app, 16, focused(frame))
        self.assertEqual(app._resume_state.action_id, "mute")
        self.assertIs(app._resume_state.visible_action_parameters["desired_muted"], True)
        frame = callback(app, 1, focused(frame))
        self.assertTrue(app._targets[target].state["muted"])
        executed = [event for event in backend.events if event["event"] == "execute"]
        self.assertIs(executed[-1]["parameters"]["desired_muted"], True)
        self.assertIn("Unmute", frame)
        # An external mute update after the label was shown must invalidate the
        # stale desired state before it reaches the backend.
        backend._records[target].state["muted"] = False
        executed_before = len(executed)
        frame = callback(app, 1, focused(frame))
        self.assertEqual(len([event for event in backend.events if event["event"] == "execute"]), executed_before)
        self.assertIn("Observed state changed", app._resume_state.notice)
        self.assertIn("Mute", frame)

    def test_confirm_cancel_is_first_and_details_back_preserves_stable_target(self):
        app, backend = self.make(Utility.NETWORK)
        target = TargetRef("connection", "nm:uuid:home-001")
        frame = callback(app, 1, selected_target(target))
        frame = callback(app, 16, focused(frame))
        self.assertEqual(app._resume_state.action_id, "disconnect")
        frame = callback(app, 1, focused(frame))
        self.assertEqual(app._resume_state.page, Page.CONFIRM)
        choices = row_info(frame)
        self.assertEqual(choices[0]["decision"], "cancel")
        self.assertEqual(app._render_confirmation(app._resume_state, backend.target(target)).selected_index, 0)
        for invalid in ({"target": None}, {"target": {}}, {"row": "target"},
                        {"revision": "stale"}, {"action": "other"}):
            callback(app, 1, {**choices[1], **invalid})
            self.assertEqual(app._resume_state.page, Page.CONFIRM)
            self.assertFalse(backend.events)
        frame = callback(app, 1, choices[0])
        self.assertEqual(app._resume_state.page, Page.TARGET)
        self.assertFalse(backend.events)

        # Home offers Details on the target page; Back returns to the same
        # pinned native identity, then its Back returns to the selected row.
        frame = callback(app, 17, focused(frame))
        self.assertEqual(app._resume_state.action_id, "details")
        frame = callback(app, 1, focused(frame))
        self.assertEqual(app._resume_state.page, Page.DETAILS)
        back = next(item for item in row_info(frame) if item.get("row") == "back")
        frame = callback(app, 1, back)
        self.assertEqual(app._resume_state.page, Page.TARGET)
        self.assertEqual(app._resume_state.target, target)
        frame = callback(app, 17, focused(frame))
        self.assertEqual(app._resume_state.action_id, "back")
        frame = callback(app, 1, focused(frame))
        self.assertEqual(app._resume_state.page, Page.LIST)
        self.assertEqual(app._resume_state.return_target, target)
        self.assertIn("Home", frame)
        self.assertFalse(backend.events)

    def test_new_network_persistence_choice_then_one_pending_result_and_secret_pipe(self):
        sentinel = bytearray(b"fakesecretneverpersist9xq")
        app, backend = self.make(Utility.NETWORK, prompt_secret=lambda _prompt: sentinel)
        target = TargetRef("access-point", "nm:ap:studio:wlan1:02")
        frame = callback(app, 1, selected_target(target))
        frame = callback(app, 16, focused(frame))
        self.assertEqual(app._resume_state.action_id, "connect")
        frame = callback(app, 1, focused(frame))
        self.assertEqual(app._resume_state.page, Page.CONNECT_CHOICE)
        choices = row_info(frame)
        self.assertEqual(choices[0]["persistence"], "cancel")
        once = next(item for item in choices if item.get("persistence") == "once")
        frame = callback(app, 1, once)
        self.assertEqual(app._resume_state.page, Page.PENDING)
        self.assertEqual(app._resume_state.return_page, Page.TARGET)
        self.assertNotIn(b"fakesecretneverpersist9xq", frame.encode())
        self.assertFalse(any(b"fakesecretneverpersist9xq" in json.dumps(event).encode() for event in backend.events))
        self.assertEqual(sentinel, bytearray(len(sentinel)))
        frame = callback(app, 28)
        self.assertEqual(app._resume_state.page, Page.TARGET)
        self.assertEqual(len([event for event in backend.events if event["event"] == "execute"]), 1)
        self.assertEqual(len([event for event in backend.events if event["event"] == "secret-received"]), 1)
        self.assertEqual(len([event for event in backend.events if event["event"] == "pending-refresh"]), 1)
        self.assertNotIn("fakesecretneverpersist9xq", frame)

    def test_saved_network_profile_does_not_offer_a_new_persistence_choice(self):
        app, backend = self.make(Utility.NETWORK, prompt_secret=lambda _prompt: None)
        target = TargetRef("access-point", "nm:ap:studio:wlan0:01")
        selected = selected_target(target)
        frame = callback(app, 1, selected)
        frame = callback(app, 1, action_row(frame, "connect"))
        self.assertNotEqual(app._resume_state.page, Page.CONNECT_CHOICE)
        self.assertNotIn("remember or once", frame)
        execute = next(event for event in backend.events if event.get("event") == "execute")
        self.assertEqual(execute["parameters"], {})
        self.assertEqual(app._resume_state.page, Page.TARGET)


if __name__ == "__main__":
    unittest.main()
