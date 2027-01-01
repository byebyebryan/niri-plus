import json
from pathlib import Path
import subprocess
import sys
import unittest
import uuid

LIB = Path(__file__).resolve().parents[1] / "components/desktop/lib"
sys.path.insert(0, str(LIB))
from bryan_linux_controls.audio import AudioBackend, NORMAL_VOLUME
from bryan_linux_controls.model import OperationRequest, ResultKind, Utility
from test_rofi_controls import action_row, callback, focused, initial_app, row_info, selected_target


def device(name, index, percent=45, *, muted=False, available=True):
    value = round(NORMAL_VOLUME * percent / 100)
    return {
        "name": name, "description": name, "index": index, "mute": muted,
        "state": "SUSPENDED", "properties": {"object.serial": str(index + 100)},
        "volume": {"front-left": {"value": value}, "front-right": {"value": value}},
        "active_port": "port", "ports": [{"name": "port", "availability": "available" if available else "not available"}],
    }


class PrivatePactl:
    """An injected native-command peer; never executes an installed command."""

    def __init__(self):
        self.info = {"server_name": "fixture Pulse server", "server_string": "private-fixture", "cookie": "123",
                     "default_sink_name": "speakers", "default_source_name": "microphone"}
        self.sinks = [device("speakers", 1), device("headphones", 2, 30), device("hdmi", 3, available=False)]
        self.sources = [device("microphone", 4, 65, muted=True)]
        self.streams = []
        self.cards = []
        self.mutations = []
        self.commands = []
        self.ignore_writes = False
        self.fail = False

    def __call__(self, command, **kwargs):
        assert kwargs["stdin"] == subprocess.DEVNULL
        assert kwargs["timeout"] == 4
        operation, *args = command[2:]
        self.commands.append(command[2:])
        if self.fail:
            return subprocess.CompletedProcess(command, 1, "", "fixture unavailable")
        if operation == "info":
            data = self.info
        elif operation == "list":
            data = {"sinks": self.sinks, "sources": self.sources, "sink-inputs": self.streams, "cards": self.cards}[args[0]]
        elif self.ignore_writes:
            self.mutations.append(command[2:])
            data = None
        elif operation in {"move-sink-input", "set-card-profile"}:
            self.mutations.append(command[2:])
            if operation == "move-sink-input":
                record = next(s for s in self.streams if s["index"] == int(args[0]))
                record["sink"] = next(s["index"] for s in self.sinks if s["name"] == args[1])
            else:
                next(s for s in self.cards if s["name"] == args[0])["active_profile"] = args[1]
            data = None
        else:
            self.mutations.append(command[2:])
            name, *values = args
            records = self.sinks if "sink" in operation else self.sources
            if operation.startswith("set-sink-input-"):
                row = next(s for s in self.streams if s["index"] == int(name))
            else:
                row = next(r for r in records if r["name"] == name)
            if operation.startswith("set-default-"):
                self.info["default_sink_name" if "sink" in operation else "default_source_name"] = name
            elif operation.endswith("-volume"):
                for channel, value in zip(row["volume"].values(), values):
                    channel["value"] = int(value)
            elif operation.endswith("-mute"):
                row["mute"] = values[0] == "1"
            else:
                raise AssertionError(operation)
            data = None
        return subprocess.CompletedProcess(command, 0, json.dumps(data), "")


class AudioContracts(unittest.TestCase):
    def setUp(self):
        self.peer = PrivatePactl()
        self.backend = AudioBackend(runner=self.peer, pactl="fixture-pactl")

    def target(self, name):
        return next(t for t in self.backend.snapshot().targets if t.title == name)

    def request(self, target, action, **parameters):
        return OperationRequest("fixture-invocation", uuid.uuid4().hex, target.ref, action, target.revision, parameters)

    def test_repeated_volume_uses_fresh_values_and_keeps_microphone_muted(self):
        target = self.target("microphone")
        observed = []
        for _ in range(3):
            result = self.backend.execute(self.request(target, "volume-up"))
            self.assertEqual(result.kind, ResultKind.COMPLETE)
            observed.append(result.target.state["volume_percent"])
            self.assertTrue(result.target.state["muted"])
        self.assertEqual(observed, [70, 75, 80])

    def test_volume_preserves_balance(self):
        self.peer.sinks[0]["volume"]["front-left"]["value"] = 32768
        self.peer.sinks[0]["volume"]["front-right"]["value"] = 16384
        target = self.target("speakers")
        result = self.backend.execute(self.request(target, "volume-up"))
        self.assertEqual(result.target.state["volume_percent"], 55)
        values = [c["value"] for c in self.peer.sinks[0]["volume"].values()]
        self.assertLessEqual(abs(values[0] - 2 * values[1]), 1)

    def test_changed_volume_is_observed_before_adjusting(self):
        target = self.target("speakers")
        for channel in self.peer.sinks[0]["volume"].values():
            channel["value"] = round(NORMAL_VOLUME * .75)
        result = self.backend.execute(self.request(target, "volume-up"))
        self.assertEqual(result.target.state["volume_percent"], 80)

    def test_default_only_requests_one_direction_leaving_stream_policy_to_server(self):
        target = self.target("headphones")
        result = self.backend.execute(self.request(target, "set-default", direction="output"))
        self.assertTrue(result.target.state["is_default"])
        self.assertEqual(self.peer.info["default_source_name"], "microphone")
        self.assertEqual(self.peer.mutations, [["set-default-sink", "headphones"]])
        self.assertFalse(self.target("speakers").state["is_default"])

    def open_device(self, name):
        directory, app, _ = initial_app(Utility.AUDIO, self.backend)
        self.addCleanup(directory.cleanup)
        ref = next(t.ref for t in app._inventory.targets if t.title == name)
        return app, callback(app, 1, selected_target(ref))

    def test_default_requires_fresh_review_even_without_visible_streams(self):
        self.peer.sources.append(device("headset mic", 7))
        for name, direction, impact, command in (
            ("headset mic", "input", "recordings", "set-default-source"),
            ("headphones", "output", "playback", "set-default-sink"),
        ):
            with self.subTest(direction=direction):
                self.peer.mutations.clear()
                app, menu = self.open_device(name)
                self.assertIn("Active audio may follow", app._inventory.notice)
                self.assertIn(impact, menu)
                item = action_row(menu, "set-default")
                review = callback(app, 1, item)
                self.assertEqual(focused(review)["decision"], "cancel")
                self.assertIn(f"Set default {direction} to {name}", review)
                other = "output" if direction == "input" else "input"
                self.assertIn(f"Leave the default {other} unchanged", review)
                self.assertIn(impact, review)
                old = row_info(review)[1]
                menu = callback(app, 1, focused(review))
                review = callback(app, 1, action_row(menu, "set-default"))
                self.assertEqual(focused(callback(app, 1, old))["decision"], "cancel")
                self.assertFalse(self.peer.mutations)
                done = callback(app, 1, row_info(review)[1])
                self.assertEqual(self.peer.mutations, [[command, name]])
                self.assertEqual(focused(done)["action"], "details")
                self.assertNotIn("set-default", [r["action"] for r in row_info(done)])

    def test_changed_default_or_port_expires_routing_review(self):
        app, menu = self.open_device("headphones")
        review = callback(app, 1, action_row(menu, "set-default"))
        self.peer.info["default_sink_name"] = "hdmi"
        self.assertIn("State changed", callback(app, 1, row_info(review)[1]))
        request = self.request(self.target("headphones"), "set-default", direction="output")
        self.peer.sinks[1]["active_port"] = "other port"
        self.assertEqual(self.backend.execute(request).kind, ResultKind.ERROR)
        self.assertFalse(self.peer.mutations)

    def test_acknowledgement_alone_never_establishes_mute_volume_or_default(self):
        self.peer.ignore_writes = True
        self.peer.sources[0]["mute"] = False
        for name, action in (("microphone", "mute"), ("headphones", "volume-up"), ("headphones", "set-default")):
            with self.subTest(action=action):
                self.peer.mutations.clear()
                app, menu = self.open_device(name)
                if action == "set-default":
                    review = callback(app, 1, action_row(menu, action))
                    self.assertFalse(self.peer.mutations)
                    result = callback(app, 1, row_info(review)[1])
                else:
                    adjust = callback(app, 1, action_row(menu, "adjust"))
                    result = callback(app, 1, action_row(adjust, action))
                self.assertIn("Could not verify", result)
                self.assertEqual(focused(result)["action"], "details" if action == "set-default" else "back")
                if action == "mute":
                    self.assertIn("Unmuted", result)
                callback(app, 1, focused(result))
                self.assertEqual(len(self.peer.mutations), 1)

    def test_adjust_reads_only_the_pinned_family_before_and_after_the_write(self):
        for name, family in (("speakers", "sinks"), ("microphone", "sources")):
            app, menu = self.open_device(name)
            adjust = callback(app, 1, action_row(menu, "adjust"))
            for action in ("volume-up", "volume-down"):
                self.peer.commands.clear()
                adjust = callback(app, 1, action_row(adjust, action))
                reads = [["info"], ["list", family], ["info"]]
                self.assertEqual(self.peer.commands, reads + [self.peer.mutations[-1]] + reads)
                self.assertEqual(focused(adjust)["action"], action)
                self.assertEqual(app._targets[app._resume_state.target].state["muted"], name == "microphone")
        self.peer.mutations.clear()
        self.peer.sources[0]["properties"]["object.serial"] = "new"
        result = callback(app, 1, focused(adjust))
        self.assertFalse(self.peer.mutations)
        self.assertNotIn("volume-up", [entry.get("action") for entry in row_info(result)])

    def test_volume_readback_allows_rounding_but_checks_every_channel_and_the_limit(self):
        original = self.peer
        offset = 2

        def rounded(command, **kwargs):
            answer = original(command, **kwargs)
            if command[2] == "set-sink-volume":
                original.sinks[0]["volume"]["front-right"]["value"] -= offset
            return answer

        self.backend = AudioBackend(runner=rounded, pactl="fixture-pactl")
        target = self.target("speakers")
        self.assertEqual(self.backend.execute(self.request(target, "volume-up")).kind, ResultKind.COMPLETE)
        offset = NORMAL_VOLUME // 20
        self.assertEqual(self.backend.execute(self.request(target, "volume-up")).kind, ResultKind.ERROR)
        self.peer.ignore_writes = True
        self.backend = AudioBackend(runner=self.peer, pactl="fixture-pactl")
        for level, expected in ((NORMAL_VOLUME - 2, ResultKind.ERROR), (NORMAL_VOLUME, ResultKind.COMPLETE)):
            for channel in self.peer.sinks[0]["volume"].values():
                channel["value"] = level
            self.assertEqual(self.backend.execute(self.request(target, "volume-up")).kind, expected)

    def test_mute_uses_explicit_intent_instead_of_inverting_external_state(self):
        target = self.target("microphone")
        self.peer.sources[0]["mute"] = False
        result = self.backend.execute(self.request(target, "mute", desired_muted=False))
        self.assertFalse(result.target.state["muted"])
        self.assertEqual(self.peer.mutations[-1], ["set-source-mute", "microphone", "0"])

    def test_quantization_never_hides_a_volume_step_in_the_wrong_direction(self):
        channels = self.peer.sinks[0]["volume"]

        def reversed_step(command, **kwargs):
            answer = self.peer(command, **kwargs)
            if command[2] == "set-sink-volume":
                for value in channels.values():
                    value["value"] = observed
            return answer

        self.backend = AudioBackend(runner=reversed_step, pactl="fixture-pactl")
        for action, before, observed in (("volume-up", NORMAL_VOLUME - 2, NORMAL_VOLUME - 10),
                                         ("volume-down", 3, 6)):
            with self.subTest(action=action):
                for value in channels.values():
                    value["value"] = before
                result = self.backend.execute(self.request(self.target("speakers"), action))
                self.assertEqual(result.kind, ResultKind.ERROR)

    def test_old_server_or_reused_node_identity_cannot_operate(self):
        target = self.target("speakers")
        self.peer.info["cookie"] = "different-server"
        self.assertEqual(self.backend.execute(self.request(target, "volume-up")).kind, ResultKind.ERROR)
        self.assertEqual(self.peer.mutations, [])
        target = self.target("speakers")
        self.peer.sinks[0]["properties"]["object.serial"] = "replacement"
        self.assertEqual(self.backend.execute(self.request(target, "volume-up")).kind, ResultKind.ERROR)
        self.assertEqual(self.peer.mutations, [])

    def test_unavailable_and_unknown_volume_do_not_mutate(self):
        target = self.target("hdmi")
        self.assertEqual(self.backend.actions(target.ref), ())
        self.assertEqual(self.backend.execute(self.request(target, "volume-up")).kind, ResultKind.ERROR)
        self.peer.sinks[0].pop("volume")
        target = self.target("speakers")
        self.assertIsNone(target.state["volume_percent"])
        self.assertEqual(self.backend.execute(self.request(target, "volume-up")).kind, ResultKind.ERROR)
        self.assertEqual(self.peer.mutations, [])

    def test_duplicate_request_is_not_applied_twice(self):
        target = self.target("speakers")
        request = self.request(target, "volume-up")
        first = self.backend.execute(request)
        self.assertEqual(first, self.backend.execute(request))
        self.assertEqual(len(self.peer.mutations), 1)

    def test_volume_limit_and_gradual_reduction_of_preexisting_amplification(self):
        for channel in self.peer.sinks[0]["volume"].values():
            channel["value"] = round(NORMAL_VOLUME * 1.5)
        target = self.target("speakers")
        up = self.backend.execute(self.request(target, "volume-up"))
        self.assertEqual(up.target.state["volume_percent"], 150)
        down = self.backend.execute(self.request(target, "volume-down"))
        self.assertEqual(down.target.state["volume_percent"], 145)

    def test_server_unavailable_is_explicit_and_does_not_invent_values(self):
        self.peer.fail = True
        snapshot = self.backend.snapshot()
        self.assertEqual(snapshot.targets, ())
        self.assertIn("rejected", snapshot.notice)
        self.assertEqual(self.peer.mutations, [])


class PlaybackContracts(unittest.TestCase):
    def setUp(self):
        self.reset_devices()

    def reset_devices(self):
        self.peer = PrivatePactl()
        self.backend = AudioBackend(runner=self.peer, pactl="fixture-pactl")
        for i in (11, 12):
            stream = device("player", i)
            stream.update(client=42, sink=1)
            stream["properties"].update({"application.name": "Player & Co", "media.name": "private-song"})
            self.peer.streams.append(stream)
        self.peer.cards.append(dict(name="bluez_card.XX", index=7, properties={"device.description": "Headset"},
                                    active_profile="a2dp-sink", profiles={
                                        "a2dp-sink": dict(description="Music", available=True),
                                        "headset-head-unit": dict(description="Hands-free", available=True),
                                        "headset-head-unit-msbc": dict(description="Unavailable", available=False),
                                        "off": dict(description="Off", available=True),
                                    }))

    def target(self, kind):
        return next(t for t in self.backend.snapshot().targets if t.ref.kind == kind)

    def choose(self, target, prefix):
        item = next(a for a in self.backend.actions(target.ref) if a.action_id.startswith(prefix))
        return OperationRequest("test", uuid.uuid4().hex, target.ref, item.action_id, target.revision, item.parameters)

    def test_move_by_identity_and_keep_other_streams_and_defaults(self):
        streams = [t for t in self.backend.snapshot().targets if t.ref.kind == "audio-stream"]
        self.assertNotEqual(streams[0].title, streams[1].title)
        self.assertNotIn("private-song", repr(streams))
        actions = self.backend.actions(streams[0].ref)
        self.assertFalse(any(a.action_id == "set-default" for a in actions))
        self.assertEqual([a.label for a in actions if a.action_id.startswith("move-")], ["Move to headphones · #2"])
        result = self.backend.execute(self.choose(streams[0], "move-"))
        self.assertEqual(result.kind, ResultKind.COMPLETE)
        self.assertIn("headphones", result.target.summary)
        self.assertEqual(self.peer.mutations, [["move-sink-input", "11", "headphones"]])
        self.assertEqual(self.peer.info["default_sink_name"], "speakers")
        self.assertEqual(self.peer.streams[1]["sink"], 1)

    def test_mute_and_level_use_only_one_playback_stream(self):
        result = self.backend.execute(self.choose(self.target("audio-stream"), "mute"))
        self.assertTrue(result.target.state["muted"])
        result = self.backend.execute(self.choose(result.target, "volume-up"))
        self.assertEqual(result.target.state["volume_percent"], 50)
        self.assertTrue(result.target.state["muted"])
        self.assertFalse(self.peer.streams[1]["mute"])
        self.assertEqual([m[0] for m in self.peer.mutations], ["set-sink-input-mute", "set-sink-input-volume"])

    def test_dropped_playback_changes_and_profile_change_fail_readback(self):
        self.peer.ignore_writes = True
        for family, action in (("audio-stream", "mute"), ("audio-stream", "volume-up"),
                               ("audio-stream", "move-"), ("audio-card", "card-profile-")):
            request = self.choose(self.target(family), action)
            result = self.backend.execute(request)
            self.assertEqual(result.kind, ResultKind.ERROR)
            self.assertIn("Could not verify", result.message)
            self.assertEqual(result, self.backend.execute(request))
        self.assertEqual(len(self.peer.mutations), 4)

    def test_stale_source_destination_or_session_refuses_move(self):
        for what in ("stream", "output", "route", "cookie", "closed", "params"):
            with self.subTest(what=what):
                self.reset_devices()
                request = self.choose(self.target("audio-stream"), "move-")
                if what == "stream":
                    self.peer.streams[0]["properties"]["object.serial"] = "reused"
                if what == "output":
                    self.peer.sinks[1]["properties"]["object.serial"] = "reused"
                if what == "route":
                    self.peer.streams[0]["sink"] = 2
                if what == "cookie":
                    self.peer.info["cookie"] = "new"
                if what == "closed":
                    self.peer.streams.pop(0)
                if what == "params":
                    request = self.choose(self.target("audio-stream"), "move-")
                    request.parameters["output"] = "other"
                self.assertEqual(self.backend.execute(request).kind, ResultKind.ERROR)
                self.assertFalse(self.peer.mutations)

    def test_relative_volume_and_mute_only_leaf_use_observed_capabilities(self):
        directory, app, _ = initial_app(Utility.AUDIO, self.backend)
        self.addCleanup(directory.cleanup)
        target = self.target("audio-stream")
        frame = callback(app, 1, selected_target(target.ref))
        adjust = callback(app, 1, action_row(frame, "adjust"))
        for channel in self.peer.streams[0]["volume"].values():
            channel["value"] = round(NORMAL_VOLUME * 0.6)
        changed = callback(app, 1, action_row(adjust, "volume-up"))
        self.assertEqual(self.backend.target(target.ref).state["volume_percent"], 65)
        self.peer.streams[0]["volume"] = {}
        frame = callback(app, 1, action_row(changed, "back"))
        adjust = callback(app, 1, action_row(frame, "adjust"))
        self.assertEqual([r["action"] for r in row_info(adjust)], ["mute", "back"])
        self.assertEqual(focused(adjust)["action"], "mute")
        callback(app, 1, focused(adjust))
        self.assertTrue(self.peer.streams[0]["mute"])

    def test_profile_is_verified_when_no_alternatives_remain(self):
        self.peer.cards[0]["profiles"]["a2dp-sink"]["available"] = False
        request = self.choose(self.target("audio-card"), "card-profile-")
        result = self.backend.execute(request)
        self.assertEqual(result.kind, ResultKind.COMPLETE)
        self.assertEqual(result.target.state["profile"], "headset-head-unit")
        self.assertFalse(self.backend.actions(result.target.ref))

    def test_bluetooth_card_only_reports_supported_changes_and_needs_confirmation(self):
        target = self.target("audio-card")
        action, = self.backend.actions(target.ref)
        self.assertEqual(action.label, "Hands-free")
        d, app, _ = initial_app(Utility.AUDIO, self.backend)
        self.addCleanup(d.cleanup)
        frame = callback(app, 1, selected_target(target.ref))
        self.assertEqual(focused(callback(app, 16, focused(frame)))["action"], "back")
        review = callback(app, 1, action_row(frame, action.action_id))
        self.assertEqual(focused(review)["decision"], "cancel")
        self.assertFalse(self.peer.mutations)
        result = callback(app, 1, row_info(review)[1])
        self.assertIn("Hands-free", result)
        self.assertEqual(self.peer.mutations, [["set-card-profile", "bluez_card.XX", "headset-head-unit"]])
        self.assertEqual(focused(result)["action"], "details")

    def test_stale_headset_profile_or_recreated_card_cannot_switch(self):
        req = self.choose(self.target("audio-card"), "card-profile-")
        self.peer.cards[0]["properties"]["object.serial"] = 123
        self.assertEqual(self.backend.execute(req).kind, ResultKind.ERROR)
        req = self.choose(self.target("audio-card"), "card-profile-")
        self.peer.cards[0]["profiles"]["headset-head-unit"]["available"] = False
        self.assertEqual(self.backend.execute(req).kind, ResultKind.ERROR)
        self.assertFalse(self.peer.mutations)


if __name__ == "__main__":
    unittest.main()
