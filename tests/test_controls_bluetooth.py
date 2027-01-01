import copy
from dataclasses import replace
from pathlib import Path
import sys
import unittest
from unittest import mock
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "components/desktop/lib"))
from bryan_linux_controls.bluetooth import ADAPTER, BATTERY, DEVICE, BluetoothBackend, BluetoothError, BluezBus
from bryan_linux_controls.inventory import PickerInventory
from bryan_linux_controls.model import ActionKind, Availability, OperationRequest, ResultKind


class OwnedBluezPeer:
    def __init__(self):
        self.epoch = ":fixture.1"
        self.adapter = "/org/bluez/hci0"
        self.device = self.adapter + "/dev_AA_BB_CC_DD_EE_FF"
        self.data = {
            self.adapter: {ADAPTER: {"Address": "00:11:22:33:44:55", "Alias": "Fixture adapter", "Powered": True}},
            self.device: {DEVICE: {"Address": "AA:BB:CC:DD:EE:FF", "AddressType": "public", "Adapter": self.adapter,
                                    "Alias": "Fixture headphones", "Connected": False, "Paired": True, "Trusted": False},
                          BATTERY: {"Percentage": 82}},
        }
        self.calls = []
        self.jobs = []
        self.fail = False
        self.closed = False
        self.watchers = []

    def watch_advertisements(self, owner, paths):
        self.watchers.append(paths)
        return lambda: self.watchers.remove(paths)

    def owner(self):
        if self.fail:
            raise BluetoothError("Bluetooth service unavailable")
        return self.epoch

    def objects(self):
        return self.owner(), copy.deepcopy(self.data)

    def call(self, owner, path, interface, method, signature="()", values=()):
        assert owner == self.epoch
        if method == "RemoveDevice":
            self.calls.append((path, interface, method, signature, values))
            del self.data[values[0]]
            return ()
        self.calls.append((path, interface, method))
        return ()

    def set_power(self, owner, path, desired):
        assert owner == self.epoch
        self.calls.append((path, ADAPTER, "Powered", desired))
        self.data[path][ADAPTER]["Powered"] = desired

    def start(self, owner, path, interface, method):
        self.calls.append((path, interface, method))
        pending = {"done": False, "error": None, "stopped": False}
        self.jobs.append(pending)
        return pending

    def stop_waiting(self, pending):
        pending["stopped"] = True

    def close(self):
        self.closed = True


class BluetoothContracts(unittest.TestCase):
    def setUp(self):
        self.peer = OwnedBluezPeer()
        self.now = 0
        self.backend = BluetoothBackend(peer=self.peer, clock=lambda: self.now, scan_seconds=30)
        self.addCleanup(self.backend.close)

    def target(self, kind):
        return next(t for t in self.backend.snapshot().targets if t.ref.kind == kind)

    def request(self, target, action, **parameters):
        return OperationRequest("fixture", uuid.uuid4().hex, target.ref, action, target.revision, parameters)

    def test_open_is_passive_and_pairing_is_not_connection(self):
        device = self.target("bluetooth-device")
        self.assertFalse(device.active)
        self.assertTrue(device.state["paired"])
        self.assertFalse(device.state["connected"])
        self.assertIsNone(device.state["battery_percent"])
        self.assertEqual(self.peer.calls, [])

    def test_connected_zero_battery_is_real_zero_not_unknown(self):
        self.peer.data[self.peer.device][DEVICE]["Connected"] = True
        self.peer.data[self.peer.device][BATTERY]["Percentage"] = 0
        device = self.target("bluetooth-device")
        self.assertTrue(device.active)
        self.assertEqual(device.state["battery_percent"], 0)

    def forget_request(self, target):
        action = next(a for a in self.backend.actions(target.ref) if a.action_id == "forget-device")
        self.assertEqual(action.kind, ActionKind.CONFIRM)
        self.assertTrue(action.enabled)
        return self.request(target, action.action_id, **action.parameters)

    def test_forget_uses_the_reviewed_adapter_even_with_duplicate_names_and_addresses(self):
        other = "/org/bluez/hci1"
        twin = self.peer.device.replace(self.peer.adapter, other)
        self.peer.data[other] = {ADAPTER: {"Address": "00:11:22:33:44:66", "Powered": True}}
        self.peer.data[twin] = copy.deepcopy(self.peer.data[self.peer.device])
        self.peer.data[twin][DEVICE]["Adapter"] = other
        target = next(t for t in self.backend.snapshot().targets if t.state.get("adapter") == "hci0"
                      and t.ref.kind == "bluetooth-device")
        request = self.forget_request(target)
        result = self.backend.execute(request)
        self.assertEqual(result.kind, ResultKind.COMPLETE)
        self.assertEqual(self.backend.execute(request), result)
        self.assertEqual(self.backend.execute(replace(request, expected_revision="changed")).kind, ResultKind.ERROR)
        self.assertEqual(self.peer.calls, [(self.peer.adapter, ADAPTER, "RemoveDevice", "(o)", (self.peer.device,))])
        self.assertNotIn(self.peer.device, self.peer.data)
        self.assertTrue(self.peer.data[twin][DEVICE]["Paired"])
        self.assertIsNone(self.backend.target(target.ref))

    def test_forget_rechecks_pairing_connection_and_identity_at_submission(self):
        original = copy.deepcopy(self.peer.data)
        for key, value in (("Paired", False), ("Connected", True), ("Connected", None), ("Trusted", True),
                           ("Address", "11:22:33:44:55:66"), ("Alias", "Changed"), ("Adapter", "/gone"),
                           ("controller", "00:00:00:00:00:01"), ("Powered", False), ("owner", ":fixture.2"),
                           ("gone", None), ("parameters", None), ("revision", None)):
            with self.subTest(key=key):
                self.peer.data = copy.deepcopy(original)
                self.peer.epoch = ":fixture.1"
                request = self.forget_request(self.target("bluetooth-device"))
                if key == "controller":
                    self.peer.data[self.peer.adapter][ADAPTER]["Address"] = value
                elif key == "Powered":
                    self.peer.data[self.peer.adapter][ADAPTER][key] = value
                elif key == "owner":
                    self.peer.epoch = value
                elif key == "gone":
                    del self.peer.data[self.peer.device]
                elif key == "parameters":
                    request = replace(request, parameters={"device_address": "11:22:33:44:55:66"})
                elif key == "revision":
                    request = replace(request, expected_revision="previous")
                else:
                    self.peer.data[self.peer.device][DEVICE][key] = value
                self.assertEqual(self.backend.execute(request).kind, ResultKind.ERROR)
                self.assertFalse(self.peer.calls)

    def test_forget_is_disabled_for_connected_and_pending_devices_and_absent_without_an_address(self):
        target = self.target("bluetooth-device")
        request = self.forget_request(target)
        result = self.backend.execute(self.request(target, "set-device-connection", desired_connected=True))
        self.assertEqual(result.kind, ResultKind.PENDING)
        self.assertEqual(self.backend.execute(request).kind, ResultKind.ERROR)
        self.peer.data[self.peer.device][DEVICE]["Connected"] = True
        action = next(a for a in self.backend.actions(target.ref) if a.action_id == "forget-device")
        self.assertFalse(action.enabled)
        self.assertIn("Disconnect", action.disabled_reason)
        self.peer.data[self.peer.device][DEVICE].update(Connected=False, Address="Unknown")
        current = self.target("bluetooth-device")
        self.assertNotIn("forget-device", [a.action_id for a in self.backend.actions(current.ref)])
        self.assertEqual(self.peer.calls, [(self.peer.device, DEVICE, "Connect")])

    def test_forget_verifies_the_reply_and_pairing_even_on_immediate_rediscovery(self):
        original = copy.deepcopy(self.peer.data)
        for scenario in ("same", "missing adapter", "new adapter", "adapter off", "unknown", "new owner",
                         "moved", "bad reply", "timeout", "unpaired"):
            with self.subTest(scenario=scenario):
                self.peer.data = copy.deepcopy(original)
                self.peer.epoch = ":fixture.1"
                request = self.forget_request(self.target("bluetooth-device"))

                def remove(*args):
                    if scenario == "timeout":
                        raise BluetoothError("private diagnostic")
                    if scenario == "missing adapter":
                        self.peer.data.clear()
                    if scenario == "new adapter":
                        del self.peer.data[self.peer.device]
                        self.peer.data[self.peer.adapter][ADAPTER]["Address"] = "00:11:22:33:44:66"
                    if scenario == "adapter off":
                        del self.peer.data[self.peer.device]
                        self.peer.data[self.peer.adapter][ADAPTER]["Powered"] = False
                    if scenario == "unknown":
                        del self.peer.data[self.peer.device][DEVICE]["Paired"]
                    if scenario == "new owner":
                        del self.peer.data[self.peer.device]
                        self.peer.epoch = ":fixture.2"
                    if scenario == "moved":
                        self.peer.data[self.peer.device + "_other"] = self.peer.data.pop(self.peer.device)
                    if scenario == "bad reply":
                        del self.peer.data[self.peer.device]
                        return (False,)
                    if scenario == "unpaired":
                        self.peer.data[self.peer.device][DEVICE]["Paired"] = False
                    return ()

                with mock.patch.object(self.peer, "call", side_effect=remove) as call:
                    result = self.backend.execute(request)
                    self.assertEqual(result.kind, ResultKind.COMPLETE if scenario == "unpaired" else ResultKind.ERROR)
                    self.assertNotIn("private diagnostic", result.message)
                    self.assertEqual(self.backend.execute(request), result)
                    call.assert_called_once()

    def test_duplicate_aliases_show_the_exact_address_and_adapter_on_review(self):
        other = "/org/bluez/hci1"
        self.peer.data[other] = copy.deepcopy(self.peer.data[self.peer.adapter])
        self.peer.data[other][ADAPTER]["Address"] = "00:11:22:33:44:99"
        clone = copy.deepcopy(self.peer.data[self.peer.device])
        clone[DEVICE].update(Adapter=other, Address="AA:77:CC:DD:EE:FF", Connected=True)
        self.peer.data[other + "/dev_AA_77_CC_DD_EE_FF"] = clone
        inventory = self.backend.snapshot()
        picker = PickerInventory.from_snapshot(inventory)
        self.assertTrue(picker.main[0].active)
        self.assertIn("1 connected", inventory.notice)
        devices = [t for t in picker.main if t.ref.kind == "bluetooth-device"]
        self.assertEqual(len({t.title for t in devices}), 2)
        for target in devices:
            self.assertIs(target.state["unique_name"], False)
            self.assertIn(target.state["adapter"], target.title)
            self.assertIn(target.state["address"], target.title)
            self.assertIn(target.state["address"], target.filter_terms)
            action = next(a for a in self.backend.actions(target.ref) if a.action_id == "set-device-trust")
            self.assertIn(target.state["address"], action.confirmation)
        self.assertEqual({inventory.find(ref).state["adapter"] for ref in picker.discovery.values()}, {"hci0", "hci1"})
        self.peer.data[other][ADAPTER]["Powered"] = False
        picker = PickerInventory.from_snapshot(self.backend.snapshot())
        self.assertEqual([inventory.find(ref).state["adapter"] for ref in picker.discovery.values()], ["hci0"])
        self.assertEqual(self.peer.calls, [])

    def test_connection_submission_rejects_renames_lost_trust_and_new_name_collisions(self):
        device = self.peer.data[self.peer.device][DEVICE]
        device["Trusted"] = True
        original = self.target("bluetooth-device")
        self.assertIs(original.state["unique_name"], True)
        self.assertIn("Trusted", original.summary)
        self.assertNotIn("Battery", original.summary)
        for change in ("rename", "trust", "duplicate"):
            with self.subTest(change=change):
                request = self.request(original, "set-device-connection", desired_connected=True)
                if change == "rename":
                    device["Alias"] = "Someone else's speaker"
                elif change == "trust":
                    device["Trusted"] = False
                else:
                    duplicate = copy.deepcopy(self.peer.data[self.peer.device])
                    duplicate[DEVICE].update(Address="44:55:66:77:88:99", Alias="ＦＩＸＴＵＲＥ   headphones")
                    self.peer.data[self.peer.adapter + "/dev_44_55_66_77_88_99"] = duplicate
                    self.assertIs(self.backend.target(original.ref).state["unique_name"], False)
                self.assertEqual(self.backend.execute(request).kind, ResultKind.ERROR)
                self.assertFalse(self.peer.calls)
                device.update(Trusted=True, Alias="Fixture headphones")

    def test_replacing_a_controller_at_the_same_path_invalidates_its_devices(self):
        self.peer.data[self.peer.device][DEVICE]["Trusted"] = True
        selected = self.target("bluetooth-device")
        request = self.request(selected, "set-device-connection", desired_connected=True)
        self.peer.data[self.peer.adapter][ADAPTER]["Address"] = "00:11:22:33:44:99"
        self.assertNotEqual(self.target("bluetooth-device").ref, selected.ref)
        self.assertEqual(self.backend.execute(request).kind, ResultKind.ERROR)
        self.assertFalse(self.peer.calls)

    def test_off_or_unknown_power_cannot_show_an_old_device_as_connected(self):
        self.peer.data[self.peer.device][DEVICE]["Connected"] = True
        for powered in (False, None):
            with self.subTest(powered=powered):
                self.peer.data[self.peer.adapter][ADAPTER]["Powered"] = powered
                snapshot = self.backend.snapshot()
                picker = PickerInventory.from_snapshot(snapshot)
                self.assertFalse(picker.discovery)
                self.assertEqual(picker.main[0].ref.kind, "bluetooth-adapter")
                self.assertFalse(any(t.active for t in picker.main))
                device = self.target("bluetooth-device")
                self.assertFalse(device.state["connected"])
                self.assertIsNone(device.state["battery_percent"])
                self.assertNotIn("Connected", device.status)
                self.assertFalse(self.backend.actions(device.ref))
        self.assertEqual(self.peer.calls, [])

    def test_missing_properties_are_unknown_and_cannot_mutate(self):
        self.peer.data[self.peer.device][DEVICE].pop("Paired")
        target = self.target("bluetooth-device")
        self.assertEqual(target.availability, Availability.UNKNOWN)
        self.assertEqual(self.backend.actions(target.ref), ())
        result = self.backend.execute(self.request(target, "set-device-connection", desired_connected=True))
        self.assertEqual(result.kind, ResultKind.ERROR)
        self.assertEqual(self.peer.calls, [])

    def test_async_acceptance_is_not_connected_success(self):
        target = self.target("bluetooth-device")
        result = self.backend.execute(self.request(target, "set-device-connection", desired_connected=True))
        self.assertEqual(result.kind, ResultKind.PENDING)
        self.assertEqual(self.backend.refresh(result.pending).kind, ResultKind.PENDING)
        self.peer.jobs[0]["done"] = True
        self.peer.data[self.peer.device][DEVICE]["Connected"] = True
        finished = self.backend.refresh(result.pending)
        self.assertEqual(finished.kind, ResultKind.COMPLETE)
        self.assertTrue(finished.target.active)
        self.assertFalse(self.peer.data[self.peer.device][DEVICE]["Trusted"])

    def test_stop_waiting_does_not_disconnect_an_external_connection(self):
        target = self.target("bluetooth-device")
        pending = self.backend.execute(self.request(target, "set-device-connection", desired_connected=True)).pending
        self.peer.data[self.peer.device][DEVICE]["Connected"] = True
        result = self.backend.cancel(pending)
        self.assertEqual(result.kind, ResultKind.CANCELLED)
        self.assertIn("may still", result.message)
        self.assertFalse(any(call[-1] == "Disconnect" for call in self.peer.calls))
        self.assertTrue(self.peer.data[self.peer.device][DEVICE]["Connected"])

    def test_power_off_rejects_changed_connected_scope(self):
        target = self.target("bluetooth-adapter")
        request = self.request(target, "set-adapter-power", desired_on=False, impact=target.state["impact"])
        self.peer.data[self.peer.device][DEVICE]["Connected"] = True
        result = self.backend.execute(request)
        self.assertEqual(result.kind, ResultKind.ERROR)
        self.assertIn("confirmation", result.message)
        self.assertEqual(self.peer.calls, [])

    def test_power_off_rechecks_connected_identity_on_the_same_bluez_path(self):
        props = self.peer.data[self.peer.device][DEVICE]
        props["Connected"] = True
        for key, value in (("Address", "00:11:22:33:44:66"), ("AddressType", "random"), ("Alias", "Other")):
            with self.subTest(key=key):
                adapter = self.target("bluetooth-adapter")
                action = self.backend.actions(adapter.ref)[0]
                request = self.request(adapter, action.action_id, **action.parameters)
                props[key] = value
                self.assertEqual(self.backend.execute(request).kind, ResultKind.ERROR)
                self.assertFalse(self.peer.calls)
                self.assertTrue(self.peer.data[self.peer.adapter][ADAPTER]["Powered"])

    def test_explicit_power_scope_and_pairing_preservation(self):
        self.peer.data[self.peer.device][DEVICE]["Connected"] = True
        target = self.target("bluetooth-adapter")
        action = self.backend.actions(target.ref)[0]
        self.assertIn("Fixture headphones", action.confirmation)
        result = self.backend.execute(self.request(target, action.action_id, **action.parameters))
        self.assertEqual(result.kind, ResultKind.COMPLETE)
        self.assertTrue(self.peer.data[self.peer.device][DEVICE]["Paired"])
        self.assertFalse(any("RemoveDevice" in call for call in self.peer.calls))

    def test_daemon_or_device_replacement_rejects_old_handles(self):
        target = self.target("bluetooth-device")
        self.peer.epoch = ":fixture.2"
        result = self.backend.execute(self.request(target, "set-device-connection", desired_connected=True))
        self.assertEqual(result.kind, ResultKind.ERROR)
        self.assertEqual(self.peer.calls, [])
        target = self.target("bluetooth-device")
        self.peer.data[self.peer.device][DEVICE]["Address"] = "DIFFERENT"
        result = self.backend.execute(self.request(target, "set-device-connection", desired_connected=True))
        self.assertEqual(result.kind, ResultKind.ERROR)
        self.assertEqual(self.peer.calls, [])

    def test_discovery_is_explicit_coalesced_and_only_owned_session_is_released(self):
        target = self.target("bluetooth-adapter")
        first = self.backend.execute(self.request(target, "start-discovery"))
        self.assertEqual(first.kind, ResultKind.PENDING)
        self.assertEqual(self.backend.execute(self.request(target, "start-discovery")).pending, first.pending)
        self.assertEqual(sum(call[-1] == "StartDiscovery" for call in self.peer.calls), 1)
        self.backend.close()
        self.assertEqual(sum(call[-1] == "StopDiscovery" for call in self.peer.calls), 1)
        self.assertTrue(self.peer.closed)
        self.assertFalse(self.peer.watchers)

    def test_discovery_timeout_takes_final_inventory_before_release_and_keeps_results(self):
        adapter = self.target("bluetooth-adapter")
        scan = self.backend.execute(self.request(adapter, "start-discovery"))
        path = self.peer.adapter + "/dev_01"
        self.peer.data[path] = {DEVICE: dict(self.peer.data[self.peer.device][DEVICE],
                                           Address="01:02:03:04:05:06", Alias="New buds", Paired=False)}
        self.now = 30
        # No intervening refresh or keyboard activity before the independent timer fires.
        self.backend._stop_discovery(adapter.ref)
        self.assertFalse(self.peer.watchers)
        done = self.backend.refresh(scan.pending)
        self.assertEqual(done.kind, ResultKind.COMPLETE)
        self.assertEqual(done.target.title, "New buds")
        self.assertTrue(self.backend.snapshot().find(done.target.ref))
        self.assertEqual([event[-1] for event in self.peer.calls], ["StartDiscovery", "StopDiscovery"])
        self.assertFalse(self.peer.jobs)

    def test_lost_discovery_remains_identifiable_but_cannot_be_paired(self):
        adapter = self.target("bluetooth-adapter")
        scan = self.backend.execute(self.request(adapter, "start-discovery"))
        path = self.peer.adapter + "/dev_02"
        self.peer.data[path] = {DEVICE: dict(self.peer.data[self.peer.device][DEVICE],
                                           Address="02:00:00:00:00:06", Alias="Passing device", Paired=False)}
        device = self.backend.cancel(scan.pending).target
        del self.peer.data[path]
        unavailable = self.backend.snapshot().find(device.ref)
        self.assertIsNotNone(unavailable)
        self.assertEqual(unavailable.availability, Availability.UNAVAILABLE)
        self.assertEqual(unavailable.title, "Passing device")
        self.assertIn("Last seen", unavailable.summary)
        self.assertFalse(self.backend.actions(device.ref))
        self.assertEqual(self.backend.execute(self.request(device, "pair-device")).kind, ResultKind.ERROR)
        self.assertFalse(self.peer.jobs)
        self.backend.execute(self.request(adapter, "start-discovery"))
        self.assertIsNone(self.backend.snapshot().find(device.ref))

    def test_cached_devices_need_a_fresh_sighting_and_results_do_not_leak_to_a_new_scan(self):
        self.peer.data[self.peer.device][DEVICE]["Paired"] = False
        adapter = self.target("bluetooth-adapter")
        first = self.backend.execute(self.request(adapter, "start-discovery"))
        self.assertEqual(len(self.backend.snapshot().targets), 1)
        self.peer.watchers[0].add(self.peer.device)
        progress = self.backend.refresh(first.pending)
        self.assertEqual(progress.kind, ResultKind.PENDING)
        self.assertIn("1 found", progress.message)
        self.assertEqual(self.backend.cancel(first.pending).kind, ResultKind.COMPLETE)
        self.assertEqual(len(self.backend.snapshot().targets), 2)
        second = self.backend.execute(self.request(adapter, "start-discovery"))
        self.assertEqual(len(self.backend.snapshot().targets), 1)
        self.backend.cancel(first.pending)
        self.assertEqual(self.backend.refresh(second.pending).kind, ResultKind.PENDING)
        self.assertEqual(len(self.peer.watchers), 1)
        self.now = 31
        self.assertEqual(self.backend.refresh(second.pending).kind, ResultKind.COMPLETE)
        self.assertFalse(self.peer.watchers)
        self.assertEqual(sum(call[-1] == "StopDiscovery" for call in self.peer.calls), 2)

    def test_pairing_method_allows_the_full_interactive_wait(self):
        bus = BluezBus.__new__(BluezBus)
        bus.Gio = mock.Mock()
        bus.context = mock.Mock()
        bus.connection = mock.Mock()
        bus._calls = {}
        for method, expected in (("Connect", 25000), ("Disconnect", 25000), ("Pair", 120000)):
            bus.start(self.peer.epoch, self.peer.device, DEVICE, method)
            self.assertEqual(bus.connection.call.call_args.args[7], expected)

    def test_pairing_rechecks_the_reviewed_device_before_registering_an_agent(self):
        props = self.peer.data[self.peer.device][DEVICE]
        props["Paired"] = False
        adapter = self.target("bluetooth-adapter")
        discovery = self.backend.execute(self.request(adapter, "start-discovery"))
        self.peer.watchers[0].add(self.peer.device)
        found = self.backend.cancel(discovery.pending).target
        self.peer.pairing_agent = mock.Mock()
        request = self.request(found, "pair-device")
        props["Alias"] = "Different headphones"
        result = self.backend.execute(request)
        self.assertEqual(result.kind, ResultKind.ERROR)
        self.assertIn("changed", result.message)
        self.peer.pairing_agent.assert_not_called()
        self.assertFalse(self.peer.jobs)

    def test_pairing_resolves_a_random_address_without_a_duplicate_last_seen_row(self):
        props = self.peer.data[self.peer.device][DEVICE]
        props.update(Paired=False, AddressType="random")
        adapter = self.target("bluetooth-adapter")
        discovery = self.backend.execute(self.request(adapter, "start-discovery"))
        self.peer.watchers[0].add(self.peer.device)
        found = self.backend.cancel(discovery.pending).target
        agent = mock.Mock(error="", challenge=None, display="")
        self.peer.pairing_agent = lambda owner, path: agent
        pending = self.backend.execute(self.request(found, "pair-device")).pending
        props.update(Paired=True, Address="02:00:00:00:00:08", AddressType="public")
        self.peer.jobs[0]["done"] = True
        result = self.backend.refresh(pending)
        self.assertEqual(result.kind, ResultKind.COMPLETE)
        self.assertNotEqual(found.ref, result.target.ref)
        self.assertIsNone(self.backend.snapshot().find(found.ref))
        self.assertFalse(result.target.state["trusted"])
        agent.close.assert_called_once()

    def test_timeout_reconciles_a_late_observed_connection(self):
        device = self.target("bluetooth-device")
        pending = self.backend.execute(self.request(device, "set-device-connection", desired_connected=True)).pending
        self.peer.data[self.peer.device][DEVICE]["Connected"] = True
        self.now = 26
        result = self.backend.refresh(pending)
        self.assertEqual(result.kind, ResultKind.COMPLETE)
        self.assertTrue(result.target.active)
        self.assertEqual([call[-1] for call in self.peer.calls], ["Connect"])

    def test_discovery_close_does_not_send_to_replacement_daemon(self):
        target = self.target("bluetooth-adapter")
        self.backend.execute(self.request(target, "start-discovery"))
        self.peer.epoch = ":replacement"
        self.backend.close()
        self.assertFalse(any(call[-1] == "StopDiscovery" for call in self.peer.calls))

    def test_timeout_stops_observation_without_rollback(self):
        target = self.target("bluetooth-device")
        pending = self.backend.execute(self.request(target, "set-device-connection", desired_connected=True)).pending
        self.now = 30
        result = self.backend.refresh(pending)
        self.assertEqual(result.kind, ResultKind.ERROR)
        self.assertIn("unknown", result.message)
        self.assertTrue(self.peer.jobs[0]["stopped"])
        self.assertFalse(any(call[-1] == "Disconnect" for call in self.peer.calls))

    def test_service_unavailable_does_not_invent_devices_or_start_service(self):
        self.peer.fail = True
        result = self.backend.snapshot()
        self.assertEqual(result.targets, ())
        self.assertIn("unavailable", result.notice)
        self.assertEqual(self.peer.calls, [])


if __name__ == "__main__":
    unittest.main()
