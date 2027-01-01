import importlib.util
import hashlib
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urljoin, urlsplit

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("bryan_linux_build", ROOT / "scripts/build.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


def demo_provenance_fixture():
    producer = json.loads((ROOT / "data/components.json").read_text())["producer"]
    identity_hash = hashlib.sha256((ROOT / "design/identity.json").read_bytes()).hexdigest()
    files = [
        {"path": path, "sha256": "0" * 64, "license": builder.DEMO_ASSET_LICENSES[path], "source": "staged Arch guest", "description": "demo media"}
        for path in builder.DEMO_ASSETS
    ]
    clips = []
    for name, contract in builder.DEMO_CLIPS.items():
        swaync_pin = builder.SWAYNC_CLIP_PINS.get(name)
        clips.append({
            "id": name,
            "video": contract["video"],
            "poster": contract["poster"],
            "width": contract.get("dimensions", (1920, 1080))[0],
            "height": contract.get("dimensions", (1920, 1080))[1],
            "duration_seconds": 30.0,
            "frame_count": 900,
            "average_frame_rate": "30000/1001",
            "video_codec": "h264",
            "pixel_format": "yuv420p",
            "capture_date": "2026-10-27",
            "source_capture_sha256": None if name == "overview" else "0" * 64,
            "source_captures": [
                {"path": "assets/demo-browser-files.mp4", "sha256": "0" * 64, "trim_range_seconds": [0, 30]}
            ] if name == "overview" else None,
            "poster_source": {"path": contract["poster"], "sha256": "0" * 64},
            "reuse_reason": "Reuse fixture reason",
            "audio": "none",
            "fixture_label": "Public sample content; guest CPU/RAM/network readings are actual",
            "processing_notes": ["site-ready H.264 derivative"],
            "agent_review": "passed",
            "automated_review": "passed",
            "human_review": "pending",
            **({"additional_source_versions": {"swaync": dict(swaync_pin)}} if swaync_pin else {}),
        })
        if name == "daily-controls-800":
            clips[-1].update({
                "capture_label": "Nested Niri session with sample devices",
                "capture_receipt_path": "docs/planning/daily-controls-capture-20261230.md",
                "source_versions": {
                    "components": builder.component_releases()["0.13.1"],
                    "identity": {"path": "design/identity.json", "sha256": identity_hash},
                },
                "chapters": [{"seconds": 0, "title": "Desktop"}, {"seconds": 14, "title": "System"}],
            })
    return {
        "files": files,
        "desktop_demos": {
            "capture_label": "Staged Arch Linux x86_64 guest",
            "source_versions": {
                "niri": "26.04",
                "components": {key: producer[key] for key in ("version", "source_commit", "archive_sha256", "manifest_sha256")},
                "identity": {"path": "design/identity.json", "sha256": identity_hash},
            },
            "capture_receipt_path": "docs/planning/desktop-demonstration-receipt.md",
            "separate_guest_checks": [{
                "id": "wlr-whole-monitor-sharing",
                "recorded_in_clips": False,
                "scope": "Staged guest only; not a fleet/default adoption",
            }],
            "clips": clips,
        },
    }


class BuildContracts(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="bryan-linux-check-")
        self.addCleanup(self.directory.cleanup)
        self.output = Path(self.directory.name) / "site"

    def test_complete_site_has_checked_links_and_only_allowlisted_planning_docs(self):
        result = builder.build(self.output)
        self.assertEqual(result["pages"], 26)
        self.assertGreater(result["local_links"], 200)
        self.assertEqual(
            {path.relative_to(self.output).as_posix() for path in (self.output / "docs").rglob("*") if path.is_file()},
            {
                "docs/planning/arch-installation-receipt.md",
                "docs/planning/components-0.3.1-receipt.md",
                "docs/planning/black-workspace-receipt.md",
                "docs/planning/resource-and-showcase-receipt.md",
                "docs/planning/desktop-800-receipt.md",
                "docs/planning/capture-refresh-git-800-receipt.md",
                "docs/planning/capture-refresh-site-800-receipt.md",
                "docs/planning/agent-plus-800-receipt.md",
                "docs/planning/daily-controls-capture-20261230.md",
                "docs/planning/bryan-linux-preview-20270101.md",
                "docs/planning/desktop-demonstration-receipt.md",
                "docs/planning/desktop-away-integration.md",
                "docs/planning/rofi-controls-implementation-receipt.md",
                "docs/planning/swaync-reference-sync-20261107.md",
                "docs/planning/swaync-reference-release2-20261114.md",
                "docs/planning/reference-qualification-20261108.md",
            },
        )
        self.assertTrue((self.output / "tools/vm/desktop/wlr-compat/README.md").is_file())
        self.assertFalse((self.output / "AGENTS.md").exists())
        self.assertIn("I love terminal life", (ROOT / "docs/story.md").read_text())
        home = (self.output / "index.html").read_text()
        self.assertIn("Components 0.13.1 with sample devices", home)
        self.assertIn('href="/tour/#demo-daily-controls-800"', home)
        self.assertIn('href="/assets/demo-daily-controls-800.mp4#t=14"', home)
        self.assertIn('href="/assets/demo-desktop-sidebar-800.mp4#t=11"', home)
        self.assertNotIn("@@", home)
        self.assertIn('href="/tour/#native-reference-demo"', (self.output / "index.html").read_text())
        for page in self.output.rglob("*.html"):
            self.assertNotIn("https://github.com/byebyebryan/dotfiles", page.read_text())

    def test_release_guide_and_identity_use_the_new_origin(self):
        builder.build(self.output)
        self.assertEqual(builder.SITE, "https://linux.byebyebryan.com/")
        self.assertEqual(builder.BASE, "/")
        home = (self.output / "index.html").read_text()
        self.assertIn("Bryan’s Linux", home)
        self.assertIn('lang="zh-Hans">老程的 Linux', home)
        self.assertIn('href="/releases/"', home)
        self.assertIn("Earlier recordings under the name Niri Plus", home)
        self.assertIn("linux.byebyebryan.com/assets/social.png", home)
        self.assertIn("https://github.com/byebyebryan/bryan-linux", home)
        byline = self.output / "assets/fonts/byline.woff2"
        self.assertLess(byline.stat().st_size, 8192)
        releases = (self.output / "releases/index.html").read_text()
        self.assertIn("January 19", releases)
        self.assertIn("0.14.0", releases)
        self.assertIn("components-v0.13.1", releases)
        self.assertIn("bryan_linux_controls", releases)
        self.assertIn("Sitemap: " + builder.SITE + "sitemap.xml", (self.output / "robots.txt").read_text())
        sitemap = (self.output / "sitemap.xml").read_text()
        self.assertIn("<loc>" + builder.SITE + "releases/</loc>", sitemap)
        for page in self.output.rglob("*.html"):
            html = page.read_text()
            self.assertNotIn("https://dev.byebyebryan.com/niri-plus/", html, page)
            self.assertNotIn("https://github.com/byebyebryan/niri-plus/", html, page)

    def test_retired_story_redirects_without_publishing_the_notes(self):
        builder.build(self.output, portable=True)
        retired = builder.Page((self.output / "story/index.html").read_text())
        self.assertEqual(retired.canonicals, [builder.SITE])
        self.assertEqual(retired.refreshes, ["0; url=../"])
        self.assertEqual(retired.robots, ["noindex"])
        self.assertIn('href="../"', (self.output / "story/index.html").read_text())
        self.assertNotIn("story/", (self.output / "sitemap.xml").read_text())
        self.assertNotIn("docs/story.md", builder.public_files())
        for page in self.output.rglob("*.html"):
            text = page.read_text()
            self.assertNotIn("I love terminal life", text)
            self.assertFalse(any(
                urlsplit(urljoin(builder.SITE + page.relative_to(self.output).as_posix(), target)).path == builder.BASE + "story/"
                for target in builder.Page(text).links
            ), page)
        # A broken redirect must fail the same build validation as any other page.
        redirect = self.output / "story/index.html"
        redirect.write_text(redirect.read_text().replace("0; url=../", "0; url=../../"))
        with self.assertRaisesRegex(ValueError, "retired-page redirect"):
            builder.validate(self.output)

    def test_setup_audiences_share_one_detailed_guide_with_usable_text_links(self):
        builder.build(self.output, portable=True)
        overview = (self.output / "setup/index.html").read_text()
        agent = (self.output / "setup/agent/index.html").read_text()
        plain = (self.output / "setup/agent.md").read_text()
        source = (ROOT / "docs/setup-agent.md").read_text()
        self.assertIn('href="agent/"', overview)
        self.assertIn('href="agent.md"', overview)
        self.assertNotIn("sudo pacman", overview)
        self.assertIn("Execution contract", agent)
        self.assertIn("Completion report", agent)
        self.assertIn("Stage 8 gate", agent)
        self.assertIn('rel="alternate" type="text/markdown" href="../agent.md"', agent)
        # The text export preserves commands while following the generated site's routes.
        fences = r"^```[^\n]*\n(.*?)^```\s*$"
        self.assertEqual(re.findall(fences, plain, re.M | re.S), re.findall(fences, source, re.M | re.S))
        parser = builder.MarkdownIt("commonmark").enable("table")
        checked = 0
        for token in parser.parse(plain):
            for child in token.children or []:
                if child.type != "link_open":
                    continue
                url = urlsplit(urljoin(builder.SITE + "setup/agent.md", child.attrGet("href")))
                if url.netloc != urlsplit(builder.SITE).netloc or not url.path.startswith(builder.BASE):
                    continue
                dest = unquote(url.path[len(builder.BASE):])
                dest += "index.html" if dest.endswith("/") else ""
                target = self.output / dest
                self.assertTrue(target.is_file(), f"unusable agent text link: {url.geturl()}")
                if url.fragment and dest.endswith(".html"):
                    self.assertIn(unquote(url.fragment), builder.Page(target.read_text()).ids)
                checked += 1
        self.assertGreater(checked, 20)

    def test_fresh_replay_evidence_stills_are_public_and_hashed(self):
        builder.build(self.output)
        provenance = json.loads((self.output / "assets/provenance.json").read_text())
        records = {item["path"]: item for item in provenance["files"]}
        captures = {
            "assets/arch-reference/themed-greeter-after-reboot.png": "MIT",
            "assets/arch-reference/gtklock-replay-neutral-slate.png": "GPL-3.0-only",
            "assets/arch-reference/chrome-ime-replay-fractional-preedit.png": "MIT",
        }
        for path, license_name in captures.items():
            record = records[path]
            self.assertEqual(record["capture_date"], "2026-10-28")
            self.assertEqual(record["capture_label"], "Staged Arch Linux x86_64 guest, fresh E3 replay")
            self.assertEqual(record["license"], license_name)
            self.assertEqual(hashlib.sha256((self.output / path).read_bytes()).hexdigest(), record["sha256"])
        login = (self.output / "recipes/login/index.html").read_text()
        self.assertIn(f'src="{builder.BASE}assets/arch-reference/themed-greeter-after-reboot.png"', login)
        self.assertIn("installation receipt", login)
        session = (self.output / "recipes/session/index.html").read_text()
        self.assertIn(f'src="{builder.BASE}assets/arch-reference/gtklock-replay-neutral-slate.png"', session)
        self.assertIn("password field", session)
        input_recipe = (self.output / "recipes/input/index.html").read_text()
        self.assertIn(f'src="{builder.BASE}assets/arch-reference/chrome-ime-replay-fractional-preedit.png"', input_recipe)
        self.assertIn("not a remote page or account", input_recipe)
        ime = records["assets/arch-reference/chrome-ime-replay-fractional-preedit.png"]
        self.assertEqual(ime["captured_components"], "Chrome 156.0.8078.47-1; Fcitx5 5.1.23-1; fcitx5-chinese-addons 5.1.15-2")
        self.assertIn("observed packaging discrepancy", ime["component_license_sources"])
        setup = (self.output / "setup/index.html").read_text()
        self.assertIn(f'href="{builder.BASE}docs/planning/black-workspace-receipt.md#fresh-arch-reference"', setup)
        receipt = (self.output / "docs/planning/arch-installation-receipt.md").read_text()
        self.assertIn("https://dev.byebyebryan.com/niri-plus/setup/", receipt)
        self.assertNotIn("arch-installation-pass.md", receipt)

    def test_downloadable_receipts_keep_commands_and_link_to_existing_repository_sources(self):
        builder.build(self.output, portable=True)
        repository_prefix = "https://github.com/byebyebryan/bryan-linux/blob/main/"
        linked_sources = set()
        fences = r"^```[^\n]*\n(.*?)^```\s*$"
        for name in builder.PUBLIC_LOCAL_DOCS:
            if not name.endswith(".md"):
                continue
            original = (ROOT / name).read_text()
            exported = (self.output / name).read_text()
            self.assertEqual(re.findall(fences, original, re.M | re.S), re.findall(fences, exported, re.M | re.S))
            for token in builder.MarkdownIt("commonmark").enable("table").parse(exported):
                for child in token.children or []:
                    if child.type == "link_open" and child.attrGet("href").startswith(repository_prefix):
                        path = unquote(urlsplit(child.attrGet("href")).path.split("/blob/main/", 1)[1])
                        self.assertTrue((ROOT / path).is_file())
                        linked_sources.add(path)
        self.assertTrue({"docs/planning/demo-and-adoption-pass.md", "docs/planning/capture-pilot-receipt.md",
                         "tools/vm/desktop/assemble-desktop.sh", "tools/vm/README.md"} <= linked_sources)

    def test_optional_away_stager_dependencies_and_profile_are_public(self):
        builder.build(self.output, portable=True)
        paths = {
            "scripts/check-desktop-away.py",
            "scripts/stage-arch-reference.py",
            "scripts/stage-desktop-away.py",
            "tools/reference/away-inputs.json",
            "examples/session/profiles/minimal-niri/away-mode.kdl",
        }
        manifest = json.loads((self.output / "examples/manifest.json").read_text())
        records = {record["path"]: record for record in manifest["files"]}
        self.assertTrue(paths <= set(records))
        for relative in paths:
            data = (self.output / relative).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), records[relative]["sha256"], relative)

        core = json.loads((ROOT / "tools/reference/inputs.json").read_text())
        away = json.loads((self.output / "tools/reference/away-inputs.json").read_text())
        self.assertEqual(core["components"]["version"], "0.4.3")
        self.assertEqual(away["components"]["version"], "0.5.0")
        self.assertEqual(away["selected_files"], [
            "components/desktop/bin/desktop-away",
            "components/desktop/systemd/user/desktop-away.service",
        ])

    def test_native_demo_provenance_contract_requires_measured_public_evidence(self):
        manifest = demo_provenance_fixture()
        self.assertEqual(builder.validate_desktop_demo_manifest(manifest)["capture_label"], "Staged Arch Linux x86_64 guest")
        manifest["desktop_demos"]["clips"][0]["human_review"] = ""
        with self.assertRaisesRegex(ValueError, "human-review status"):
            builder.validate_desktop_demo_manifest(manifest)
        manifest = demo_provenance_fixture()
        manifest["desktop_demos"]["clips"][0]["human_review"] = "accepted after later review"
        builder.validate_desktop_demo_manifest(manifest)
        manifest = demo_provenance_fixture()
        manifest["desktop_demos"]["clips"][0]["duration_seconds"] = 0
        with self.assertRaisesRegex(ValueError, "measured duration"):
            builder.validate_desktop_demo_manifest(manifest)
        manifest = demo_provenance_fixture()
        manifest["desktop_demos"]["source_versions"]["identity"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "identity hash differs"):
            builder.validate_desktop_demo_manifest(manifest)
        manifest = demo_provenance_fixture()
        manifest["files"] = manifest["files"][:-1]
        with self.assertRaisesRegex(ValueError, "lack provenance hashes"):
            builder.validate_desktop_demo_manifest(manifest)
        manifest = demo_provenance_fixture()
        next(item for item in manifest["files"] if item["path"] == "assets/demo-information.mp4")["license"] = "MIT"
        with self.assertRaisesRegex(ValueError, "license must be GPL-3.0-only"):
            builder.validate_desktop_demo_manifest(manifest)
        manifest = demo_provenance_fixture()
        manifest["desktop_demos"]["clips"] = [next(item for item in manifest["desktop_demos"]["clips"] if item["id"] == "terminal")]
        manifest["files"] = [item for item in manifest["files"] if "demo-terminal." in item["path"]]
        self.assertEqual([item["id"] for item in builder.validate_desktop_demo_manifest(manifest)["clips"]], ["terminal"])
        with self.assertRaisesRegex(ValueError, "complete site clip inventory"):
            builder.validate_desktop_demo_manifest(manifest, require_complete=True)

    def test_swaync_clip_pins_keep_current_and_historical_package_tuples_distinct(self):
        pin_pairs = (
            ("desktop-site-800", builder.SWAYNC_PIN, builder.CURRENT_SWAYNC_PIN),
            ("desktop-sidebar-800", builder.CURRENT_SWAYNC_PIN, builder.SWAYNC_PIN),
        )
        for clip_id, expected_pin, wrong_pin in pin_pairs:
            with self.subTest(clip=clip_id):
                self.assertEqual(builder.SWAYNC_CLIP_PINS[clip_id], expected_pin)
                manifest = demo_provenance_fixture()
                clip = next(item for item in manifest["desktop_demos"]["clips"] if item["id"] == clip_id)
                self.assertEqual(clip["additional_source_versions"]["swaync"], expected_pin)
                clip["additional_source_versions"]["swaync"] = dict(wrong_pin)
                with self.assertRaisesRegex(ValueError, "exact fork and recipe source tuple"):
                    builder.validate_desktop_demo_manifest(manifest)

    def test_daily_recording_needs_its_own_source_and_ordered_chapters(self):
        for field, bad, message in (
            ("capture_label", "Staged Arch Linux guest", "sample session"),
            ("capture_receipt_path", "docs/planning/desktop-800-receipt.md", "sample session"),
            ("source_versions", demo_provenance_fixture()["desktop_demos"]["source_versions"], "sample session"),
            ("chapters", [], "chapters"),
            ("chapters", [{"seconds": 1, "title": "Late"}], "chapter"),
            ("chapters", [{"seconds": False, "title": "Bool"}], "chapter"),
            ("chapters", [None], "chapter"),
            ("chapters", [{"seconds": 0, "title": "Start"}, {"seconds": 0, "title": "Again"}], "chapter"),
            ("chapters", [{"seconds": 0, "title": "Start"}, {"seconds": 81, "title": "Beyond"}], "chapter"),
            ("chapters", [{"seconds": 0, "title": " "}], "chapter"),
        ):
            with self.subTest(field=field, value=bad):
                manifest = demo_provenance_fixture()
                clip = next(c for c in manifest["desktop_demos"]["clips"] if c["id"] == "daily-controls-800")
                clip[field] = bad
                with self.assertRaisesRegex(ValueError, message):
                    builder.validate_desktop_demo_manifest(manifest)

    def test_workflow_scene_rejects_a_mismatched_still_recording_or_time(self):
        provenance = json.loads((ROOT / "assets/provenance.json").read_text())
        records = {item["path"]: item for item in provenance["files"]}
        clips = {clip["id"]: clip for clip in provenance["desktop_demos"]["clips"]}
        scenes = provenance["desktop_walkthrough"]["scenes"]
        for field, bad in (
            ("clip_id", "desktop-sidebar-800"),
            ("image", scenes[1]["image"]),
            ("capture_utc", scenes[1]["capture_utc"]),
            ("watch_from_seconds", -1),
            ("watch_from_seconds", True),
            ("watch_from_seconds", 81),
        ):
            with self.subTest(field=field, value=bad), self.assertRaisesRegex(ValueError, "workflow scene"):
                builder.validate_workflow_scenes([dict(scenes[0], **{field: bad}), *scenes[1:]], clips, records)

    def test_reused_terminal_pilot_assets_match_their_source_receipt(self):
        provenance = builder.desktop_demo_provenance()
        clip = next(item for item in provenance["clips"] if item["id"] == "terminal")
        self.assertEqual(clip["capture_date"], "2026-10-27")
        self.assertEqual(clip["source_capture_sha256"], "b6c3c63e3d60b0fe079d8d3a74f0f8a038813c16fa27453838c77cb1f43aa240")
        self.assertEqual(clip["reuse_reason"].startswith("Reused because Niri 26.04"), True)
        self.assertEqual((clip["width"], clip["height"], clip["duration_seconds"], clip["frame_count"], clip["average_frame_rate"]), (1920, 1080, 24.467, 735, "11025/367"))
        self.assertEqual((clip["agent_review"], clip["automated_review"], clip["human_review"]), ("passed", "passed", "pending"))
        records = {item["path"]: item for item in json.loads((ROOT / "assets/provenance.json").read_text())["files"]}
        for path in (clip["video"], clip["poster"]):
            self.assertEqual(hashlib.sha256((ROOT / path).read_bytes()).hexdigest(), records[path]["sha256"])
            self.assertEqual(records[path]["license"], "MIT")

    def test_capture_pins_remain_bound_to_historical_inputs(self):
        versions = builder.desktop_demo_provenance()["source_versions"]
        self.assertEqual(versions["components"]["version"], "0.3.1")
        self.assertEqual(versions["identity"]["path"], "design/history/neutral-slate-pre-black-workspace.json")
        with tempfile.TemporaryDirectory() as temporary:
            isolated = Path(temporary)
            (isolated / "data").mkdir()
            (isolated / "design/history").mkdir(parents=True)
            (isolated / "data/component-releases.json").write_bytes((ROOT / "data/component-releases.json").read_bytes())
            frozen = versions["identity"]["path"]
            (isolated / frozen).write_bytes((ROOT / frozen).read_bytes())
            (isolated / "design/identity.json").write_text('{"different": "current design"}')
            (isolated / "data/components.json").write_text('{"producer": {"version": "future"}}')
            with patch.object(builder, "ROOT", isolated):
                builder.validate_capture_versions(versions)
                (isolated / frozen).write_text('{"changed": "historical bytes"}')
                with self.assertRaisesRegex(ValueError, "identity hash differs"):
                    builder.validate_capture_versions(versions)

    def test_capture_pins_reject_unknown_release_and_unretained_identity(self):
        original = builder.desktop_demo_provenance()["source_versions"]
        for field, invalid in (("version", "99.0.0"), ("source_commit", "0" * 40),
                               ("archive_sha256", "0" * 64), ("manifest_sha256", "0" * 64)):
            with self.subTest(field=field):
                versions = json.loads(json.dumps(original))
                versions["components"][field] = invalid
                with self.assertRaisesRegex(ValueError, "reviewed immutable release"):
                    builder.validate_capture_versions(versions)
        for invalid in (None, "../design/identity.json", "/tmp/identity.json",
                        "design/history/../identity.json", "assets/provenance.json",
                        "design/history/missing.json"):
            with self.subTest(path=invalid):
                versions = json.loads(json.dumps(original))
                versions["identity"]["path"] = invalid
                with self.assertRaisesRegex(ValueError, "identity source path"):
                    builder.validate_capture_versions(versions)

    def test_each_clip_override_has_its_own_verified_capture_tuple(self):
        manifest = demo_provenance_fixture()
        historical = builder.desktop_demo_provenance()["source_versions"]
        manifest["desktop_demos"]["clips"][0]["source_versions"] = historical
        manifest["desktop_demos"]["clips"][0]["capture_receipt_path"] = "docs/planning/black-workspace-receipt.md"
        builder.validate_desktop_demo_manifest(manifest)
        manifest["desktop_demos"]["clips"][0]["capture_receipt_path"] = "../unpublished.md"
        with self.assertRaisesRegex(ValueError, "exported public document"):
            builder.validate_desktop_demo_manifest(manifest)
        del manifest["desktop_demos"]["clips"][0]["capture_receipt_path"]
        historical["components"]["manifest_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "reviewed immutable release"):
            builder.validate_desktop_demo_manifest(manifest)

    def test_faststart_remux_requires_matching_stream_hashes_and_container_provenance(self):
        manifest = demo_provenance_fixture()
        clip = manifest["desktop_demos"]["clips"][0]
        clip["source_capture_sha256"] = "1" * 64
        clip["container_remux"] = {
            "method": "ffmpeg-copy-faststart", "reencoded": False,
            "input_sha256": "1" * 64, "output_sha256": "0" * 64,
            "input_stream_sha256": "2" * 64, "output_stream_sha256": "2" * 64,
        }
        builder.validate_desktop_demo_manifest(manifest)
        for key, value in (("reencoded", True), ("input_sha256", "3" * 64),
                           ("output_sha256", "3" * 64), ("output_stream_sha256", "3" * 64)):
            with self.subTest(field=key):
                changed = json.loads(json.dumps(manifest))
                changed["desktop_demos"]["clips"][0]["container_remux"][key] = value
                with self.assertRaisesRegex(ValueError, "remux must preserve"):
                    builder.validate_desktop_demo_manifest(changed)

    def test_native_demos_have_static_steps_controls_and_staged_provenance(self):
        builder.build(self.output)
        tour = (self.output / "tour/index.html").read_text()
        self.assertEqual(tour.count("<video "), 2)
        self.assertEqual(tour.count('controls preload="none"'), 2)
        self.assertEqual(tour.count('type="video/mp4"'), 2)
        self.assertEqual(tour.count('class="native-demo-download"'), 2)
        self.assertEqual(tour.count("Open or download MP4"), 2)
        archive = (self.output / "tour/earlier/index.html").read_text()
        self.assertEqual(archive.count("<video "), 13)
        self.assertIn('data-native-demo="desktop-sidebar-800"', tour)
        self.assertIn('data-native-demo="daily-controls-800"', tour)
        self.assertNotIn('data-native-demo="controls-sidebar-800"', tour)
        self.assertIn('data-native-demo="controls-sidebar-800"', archive)
        self.assertIn('Nested Niri session with sample devices', tour)
        self.assertIn('Components 0.13.1', tour)
        self.assertIn('Cancel the switch to Headphones', tour)
        self.assertIn('The devices and changes are simulated', " ".join(
            (self.output / "recipes/rofi-controls/index.html").read_text().split()
        ))
        self.assertNotIn('data-native-demo="desktop-git-800"', tour)
        self.assertNotIn('data-native-demo="controls-git-800"', tour)
        self.assertIn('data-native-demo="desktop-git-800"', archive)
        self.assertIn('data-native-demo="controls-git-800"', archive)
        self.assertIn('data-native-demo="desktop-site-800"', archive)
        self.assertIn('data-native-demo="controls-site-800"', archive)
        self.assertNotIn('data-native-demo="desktop-800"', tour)
        self.assertIn('data-native-demo="desktop-800"', archive)
        self.assertIn('data-native-demo="controls-800"', archive)
        self.assertIn('data-native-demo="desktop"', archive)
        self.assertNotIn('data-native-demo="overview"', tour)
        self.assertIn('href="/tour/earlier/"', tour)
        self.assertIn("Components 0.4.3", tour)
        self.assertIn("Components 0.3.1", archive)
        self.assertIn("Components 0.4.1", archive)
        self.assertNotIn(" autoplay", tour)
        self.assertIn("Mod+N", tour)
        self.assertIn("Mod+Y", tour)
        self.assertIn("public sample content", " ".join(tour.split()))
        tour_text = " ".join(tour.split())
        self.assertIn("Inspect two separate notifications from one sample app", tour_text)
        self.assertIn("toggle Do Not Disturb and restore it", tour_text)
        self.assertIn("Close and reopen the panel", tour_text)
        self.assertIn("Open Audio and inspect the default virtual devices and Details", " ".join(archive.split()))
        self.assertNotIn("Adjust the virtual output volume", tour_text)
        self.assertIn("Adjust the virtual output volume and mute state", " ".join(archive.split()))
        self.assertIn("Media provenance", tour)
        self.assertIn("Capture receipt", tour)
        self.assertIn("sharing is not shown in any clip", " ".join(tour.split()))
        self.assertIn('href="/recipes/files/"', tour)
        self.assertIn('href="/recipes/terminal/"', tour)
        self.assertIn('href="/recipes/notifications/"', tour)
        self.assertIn('href="/recipes/clipboard/"', tour)
        design = (self.output / "design/index.html").read_text()
        self.assertIn('src="/assets/arch-reference/desktop-sidebar-800.png"', design)
        self.assertIn('href="/tour/#native-reference-demo"', design)
        provenance = json.loads((self.output / "assets/provenance.json").read_text())
        self.assertEqual(len(provenance["desktop_demos"]["clips"]), 15)
        self.assertTrue(all(item["human_review"] == "pending" for item in provenance["desktop_demos"]["clips"]))
        self.assertTrue(all(item["automated_review"] == "passed" for item in provenance["desktop_demos"]["clips"]))
        sharing = provenance["desktop_demos"]["separate_guest_checks"][0]
        self.assertFalse(sharing["recorded_in_clips"])
        self.assertIn("not a fleet/default", sharing["scope"])
        overview = next(item for item in provenance["desktop_demos"]["clips"] if item["id"] == "overview")
        self.assertIsNone(overview["source_capture_sha256"])
        self.assertEqual(len(overview["source_captures"]), 3)
        for path in builder.DEMO_ASSETS:
            self.assertTrue((self.output / path).is_file(), path)
        # Freeze the November record with its original four scenes even though
        # only the SwayNC still is used in the current workflow explorer.
        november_walkthrough = provenance["desktop_walkthrough_history"][-1]
        november_paths = {
            "desktop-sidebar-800": (
                "assets/demo-desktop-sidebar-800.mp4",
                "assets/demo-desktop-sidebar-800.png",
            ),
            "controls-sidebar-800": (
                "assets/demo-controls-sidebar-800.mp4",
                "assets/demo-controls-sidebar-800.png",
            ),
        }
        november = {
            clip["id"]: clip for clip in provenance["desktop_demos"]["clips"]
            if clip["id"] in november_paths
        }
        self.assertEqual(set(november), set(november_paths))
        file_records = {item["path"]: item for item in provenance["files"]}
        for clip_id, clip in november.items():
            self.assertEqual((clip["video"], clip["poster"]), november_paths[clip_id])
            self.assertEqual((clip["width"], clip["height"]), (1280, 800))
            browser = clip["source_versions"]["browser_content"]
            self.assertEqual(browser["url"], "http://127.0.0.1:8766/")
            self.assertEqual(browser["title"], "A desktop for the way I work — Niri Plus")
            self.assertEqual(browser["source_commit"], "4672016e7cfe4f4631b67209636b0720e9068784")
            self.assertEqual(browser["source_file_count"], 203)
            self.assertTrue(browser["served_snapshot_hashes_match"])
            self.assertEqual(browser["browser_zoom_percent"], 125)
            self.assertEqual(browser["compositor_scale"], 1)
            self.assertEqual(clip["source_versions"]["public_source_commit"], "4672016e7cfe4f4631b67209636b0720e9068784")
            self.assertEqual(clip["source_versions"]["components"]["version"], "0.4.3")
            self.assertEqual(clip["source_versions"]["identity"]["path"], "design/history/neutral-slate-sidebar.json")
            self.assertEqual(clip["source_versions"]["identity"]["sha256"], "c4d61361a61dcd900e23c07d01f02ebe6b326529ccd144e86c7460d672ea1e5e")
            self.assertEqual(clip["source_versions"]["git_sample"]["working_tree"], "clean")
            self.assertNotRegex(json.dumps(clip).lower(), r"\bstory\b|/story/")
        for clip_id, clip in november.items():
            self.assertGreater(clip["duration_seconds"], 0)
            self.assertGreater(clip["frame_count"], 0)
            self.assertGreaterEqual(clip["container_frame_count"], clip["frame_count"])
            self.assertEqual((clip["video_codec"], clip["pixel_format"], clip["average_frame_rate"]), ("h264", "yuv420p", "30/1"))
            self.assertEqual(clip["full_decode"], "passed")
            self.assertTrue(clip["blackdetect"].startswith("passed;"))
            self.assertIn("no intervals", clip["blackdetect"])
        self.assertEqual(november["desktop-sidebar-800"]["additional_source_versions"]["swaync"]["version"], "0.12.6-17")
        self.assertEqual(
            next(item for item in provenance["desktop_demos"]["clips"] if item["id"] == "desktop-site-800")
            ["additional_source_versions"]["swaync"]["version"],
            "0.12.6-15",
        )

        november_file_paths = {
            *(path for clip in november.values() for path in (clip["video"], clip["poster"])),
            *(scene["image"] for scene in november_walkthrough["scenes"]),
            "assets/arch-reference/desktop-sidebar-800.png",
        }
        self.assertEqual(len(november_file_paths), 9)
        expected_november_licenses = {
            "assets/demo-desktop-sidebar-800.mp4": "GPL-3.0-only",
            "assets/demo-desktop-sidebar-800.png": "MIT",
            "assets/workflow-panel-sidebar-800.png": "GPL-3.0-only",
        }
        for media_path in november_file_paths:
            record = file_records[media_path]
            self.assertNotRegex(json.dumps(record).lower(), r"\bstory\b|/story/")
            november_asset = self.output / media_path
            self.assertTrue(november_asset.is_file(), media_path)
            self.assertEqual(hashlib.sha256(november_asset.read_bytes()).hexdigest(), record["sha256"], media_path)
            self.assertEqual(record["license"], expected_november_licenses.get(media_path, "MIT"), media_path)

        agent_record = file_records["assets/agent-plus-site-800.png"]
        agent = agent_record["agent_plus_source"]
        self.assertEqual(agent["commit"], "0230ce9288598842f5e8a6affc4593f332ba2d8a")
        self.assertEqual(agent["frame_sha256"], "3c5f2c4c5b1444ec716f7d77ebc27f1f1213449fbe07b80dddbfc521c84cce6c")
        self.assertIn("documentation sample", agent["method"])
        self.assertIn("full Agent Plus runtime is not installed or exercised", agent_record["processing"])

        # The new preview is a separate still. All published clips and their
        # supporting records stay exactly as they were before the rename.
        preview_path = "assets/workspace-preview-800.png"
        preview = file_records[preview_path]
        self.assertEqual(preview["source_commit"], "c1e8aadb0c40257b9fb49ada49ca3c50469049b1")
        self.assertEqual(hashlib.sha256((self.output / preview_path).read_bytes()).hexdigest(), preview["sha256"])
        self.assertEqual(preview["sha256"], "bb94849f2ae591f3fa6b6ec6fe245f3e41e45a0a5aed56a80f305930c1e63ccd")
        previous = dict(provenance, files=[item for item in provenance["files"] if item["path"] != preview_path])
        self.assertEqual(hashlib.sha256(json.dumps(previous, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
                         "9a6810dc0bdefd237e059b693a715d1e3c9ce3b321933af2f64d29f20ff95d5e")

        # Keep every media record from 89586c4 and check the retained files byte for byte.
        daily_media = {
            "assets/demo-daily-controls-800.mp4", "assets/demo-daily-controls-800.png",
            "assets/workflow-browser-daily-800.png", "assets/workflow-terminal-daily-800.png",
            "assets/workflow-controls-daily-800.png",
        }
        for asset in daily_media:
            data = (self.output / asset).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), file_records[asset]["sha256"])
            self.assertEqual(file_records[asset]["license"], "MIT")
        old_clips = sorted(
            (item for item in provenance["desktop_demos"]["clips"] if item["id"] != "daily-controls-800"),
            key=lambda item: item["id"],
        )
        old_file_records = sorted(
            (item for item in provenance["files"] if item["path"] not in daily_media | {preview_path}),
            key=lambda item: item["path"],
        )
        self.assertEqual(len(old_clips), 14)
        self.assertEqual(len(old_file_records), 58)
        for record in old_file_records:
            source = self.output / record["path"]
            self.assertTrue(source.is_file(), record["path"])
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), record["sha256"], record["path"])
        preserved_records = {"clips": old_clips, "files": old_file_records, "walkthrough": november_walkthrough}
        canonical = json.dumps(
            preserved_records, sort_keys=True, separators=(",", ":")
        ).encode()
        self.assertEqual(
            hashlib.sha256(canonical).hexdigest(),
            "d3bffa15d9dc9cc741dc80ff58f75573c7bf0efb4a5eaa79ca1f8d7ac86e480e",
        )
        self.assertEqual(
            november_walkthrough["related_video"],
            "assets/demo-desktop-sidebar-800.mp4",
        )
        self.assertEqual(
            {scene["image"] for scene in november_walkthrough["scenes"]},
            {"assets/workflow-browser-sidebar-800.png", "assets/workflow-terminal-sidebar-800.png",
             "assets/workflow-panel-sidebar-800.png", "assets/workflow-controls-sidebar-800.png"},
        )
        self.assertEqual(
            [(row["id"], row["clip_id"], row["watch_from_seconds"])
             for row in provenance["desktop_walkthrough"]["scenes"]],
            [("browser", "daily-controls-800", 0), ("terminal", "daily-controls-800", 8),
             ("panel", "desktop-sidebar-800", 11), ("controls", "daily-controls-800", 14)],
        )
        current_pages = [
            self.output / "index.html",
            self.output / "tour/index.html",
            self.output / "design/index.html",
            self.output / "recipes/rofi-controls/index.html",
        ]
        for path in current_pages:
            page = path.read_text()
            self.assertNotRegex(page, r"\bstory\b|/story/", str(path))

    def test_historical_component_record_retains_its_original_acceptance(self):
        producer = json.loads((ROOT / "data/history/components-0.3.1.json").read_text())
        self.assertEqual(producer["producer"]["version"], "0.3.1")
        self.assertEqual(producer["producer"]["api_version"], 1)
        self.assertEqual(producer["producer"]["source_commit"], "014a14241bd722186ae9248e71162e75cf7af7b1")
        self.assertEqual(producer["producer"]["archive_url"], "https://github.com/byebyebryan/niri-plus/releases/download/components-v0.3.1/niri-plus-components-0.3.1.tar.gz")
        self.assertEqual(producer["producer"]["archive_sha256"], "868d9de46f54af9b9f563dd52cd94df9358fafaf9c9b33666c557c05d318a843")
        self.assertEqual(producer["producer"]["manifest_sha256"], "de3e981f8bb76d2b4ccfbf7f2722e81fc9f73edf7b62de11cad55f7a209e7ed3")
        self.assertEqual(producer["producer"]["publication_status"], "published and direct-download verified")
        self.assertEqual(producer["producer"]["changed_payloads"], ["components/shell/p10k-custom-segments.zsh"])
        self.assertEqual(producer["producer"]["deterministic_builds"], 2)
        self.assertEqual(producer["consumer"]["final_source_revision"], "43d84fe54a8b07c405fc4461fda5fa14f605043e")
        self.assertEqual(producer["consumer"]["shell_adoption_revision"], "c8e058ed491b63b734c591c6dcff2d21ede7f03e")
        appearance = producer["modules"]["appearance"]
        self.assertTrue(appearance["fleet_rollout_complete"])
        self.assertIn("converged", appearance["consumer_status"])
        self.assertEqual(producer["consumer"]["appearance_adoption_revision"], "9f2bf9689d27a5698c25c0e604a835b5370b0624")
        self.assertEqual(appearance["verified_derived_outputs_per_host"], 39)
        self.assertEqual(appearance["native_isolated_checks"]["qualification_release"], "0.3.0")
        self.assertIn("Historical 0.3.0 appearance qualification", appearance["evidence"])
        self.assertIn("no toolkit, image, or physical qualification was rerun", appearance["evidence"])
        self.assertEqual(appearance["guarded_greeter_checks"]["profiles"], 3)
        self.assertEqual(appearance["guarded_greeter_checks"]["privileged_write_requests"], 0)
        self.assertIn("not rerun for 0.3.1", appearance["native_isolated_checks"]["status"])

        shell = producer["modules"]["shell"]
        maintenance = shell["maintenance_acceptance"]
        self.assertIn("4d4066b", maintenance["regression_provenance"])
        self.assertEqual(maintenance["fixture"], {
            "capacity_percent": 75,
            "power": "10.0W",
            "eta": "3:00",
            "stderr": "empty",
        })
        self.assertEqual(
            (maintenance["selected_targets_per_host"], maintenance["target_drift_per_host"], maintenance["unchanged_other_targets_per_host"]),
            (35, 0, 34),
        )
        self.assertEqual(maintenance["owned_full_prompt_pty_hosts"], ["Carbon", "Starship", "Snap"])
        self.assertEqual(maintenance["repeat_apply"], "no writes")
        self.assertFalse(maintenance["hosts"]["carbon"]["official_prompt_target_changed"])
        self.assertTrue(maintenance["hosts"]["carbon"]["trial_removed"])
        self.assertTrue(maintenance["hosts"]["carbon"]["trial_bytes_match_official_payload"])
        self.assertTrue(maintenance["hosts"]["snap"]["preexisting_package_manifest_edit_preserved"])

        self.assertTrue(producer["modules"]["shell"]["headless"])
        self.assertFalse(producer["modules"]["shell"]["requires_niri_or_wayland"])
        self.assertIn("0.3.1 staging reverified", shell["runtime_cache_evidence"])
        self.assertIn("synthetic cache layout and tamper checks", shell["runtime_cache_evidence"])
        self.assertIn("no plugin revision changed", shell["runtime_cache_evidence"])
        self.assertIn("every loaded byte", producer["modules"]["shell"]["runtime_cache_evidence"])
        self.assertIn("alignment bytes", producer["modules"]["shell"]["runtime_cache_evidence"])

        builder.build(self.output)
        self.assertEqual(
            (self.output / "data/components.json").read_bytes(),
            (ROOT / "data/components.json").read_bytes(),
        )
        source_map = (self.output / "components/index.html").read_text()
        self.assertIn("independent selections", source_map.lower())
        self.assertIn("private chezmoi", source_map.lower())
        self.assertIn("0.4.1", source_map)
        self.assertIn("generated files keep their existing public paths", source_map.lower())
        history = (self.output / "docs/planning/components-0.3.1-receipt.md").read_text()
        self.assertIn("0.3.1 shell maintenance acceptance", history)
        self.assertIn("historical 0.3.0", history)
        self.assertIn("c8e058ed491b63b734c591c6dcff2d21ede7f03e", history)

    def test_current_component_record_agrees_with_published_and_installed_tuple(self):
        current = json.loads((ROOT / "data/components.json").read_text())
        setup = json.loads((ROOT / "data/setup.json").read_text())
        released = builder.component_releases()[current["producer"]["version"]]
        for field, expected in released.items():
            self.assertEqual(current["producer"][field], expected)
        self.assertEqual(current["producer"]["version"], setup["component_version"])
        self.assertEqual(current["identity"]["sha256"], setup["canonical_identity_sha256"])
        self.assertEqual(current["identity"]["sha256"], hashlib.sha256((ROOT / current["identity"]["path"]).read_bytes()).hexdigest())
        self.assertTrue(current["modules"]["appearance"]["fleet_rollout_complete"])
        self.assertEqual(current["modules"]["appearance"]["verified_derived_outputs_per_host"], 41)
        # Reference qualification has its own immutable tuple; it may lag a later producer.
        inputs = json.loads((ROOT / "tools/reference/inputs.json").read_text())
        reference = current["reference"]
        self.assertEqual(inputs["components"]["version"], reference["qualified_version"])
        qualified = builder.component_releases()[reference["qualified_version"]]
        for field, expected in qualified.items():
            self.assertEqual(inputs["components"][field], expected)
        self.assertEqual(inputs["identity"]["sha256"], reference["identity_sha256"])
        self.assertEqual(inputs["public_source"]["commit"], reference["public_source_commit"])

    def test_public_pages_reject_private_report_links(self):
        builder.build(self.output)
        path = self.output / "design/contrast/index.html"
        path.write_text(path.read_text().replace(
            "</main>", '<a href="http://workstation:8787/reports/old/">Earlier study</a></main>'
        ))
        with self.assertRaisesRegex(ValueError, "non-public link host"):
            builder.validate(self.output)

    def test_public_setup_markdown_rejects_internal_links(self):
        builder.build(self.output)
        page = self.output / "setup/agent.md"
        text = page.read_text() + "\n[Study](//desk.local/earlier/)\n"
        page.write_text(text)
        with patch.object(builder, "agent_markdown", return_value=text):
            with self.assertRaisesRegex(ValueError, "non-public link host"):
                builder.validate(self.output)

    def test_link_hosts_are_checked_without_dns(self):
        for target in ("//desk.local./file", "http://localhost:8000", "http://192.168.1.2/",
                       "http://[::1]/", "https://WORKSTATION./", "file:///tmp/preview.html"):
            with self.subTest(target=target), self.assertRaises(ValueError):
                builder.public_url("setup/agent.md", target)
        for target in ("../reference/", "#terminal", "https://github.com/byebyebryan/bryan-linux"):
            with self.subTest(target=target):
                self.assertEqual(builder.public_url("setup/agent.md", target).scheme, "https")

    def test_broken_local_anchor_is_rejected(self):
        builder.build(self.output)
        page = self.output / "index.html"
        page.write_text(page.read_text().replace("#browser-and-files", "#missing-workflow"))
        with self.assertRaisesRegex(ValueError, "missing anchor"):
            builder.validate(self.output)

    def test_changed_attributed_media_is_rejected(self):
        builder.build(self.output)
        (self.output / "assets/agent-plus.png").write_bytes(b"not the attributed image")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            builder.validate(self.output)

    def test_changed_example_is_rejected(self):
        builder.build(self.output)
        (self.output / "examples/niri/config.kdl").write_text("changed example")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            builder.validate(self.output)

    def test_unexpected_public_file_is_rejected(self):
        builder.build(self.output)
        (self.output / "private-note.txt").write_text("not public")
        with self.assertRaisesRegex(ValueError, "public inventory"):
            builder.validate(self.output)

    def test_identity_is_one_theme_from_the_reviewed_source(self):
        builder.build(self.output)
        identity = json.loads((self.output / "data/identity.json").read_text())
        self.assertEqual(identity["selected_candidate"], "neutral-slate")
        self.assertEqual(identity["direction"]["id"], "neutral-slate")
        self.assertEqual(identity["direction"]["ui_font"], "Noto Sans")
        self.assertEqual(identity["direction"]["mono_font"], "MesloLGS Nerd Font")
        self.assertEqual(identity["theme_scope"]["supported_target_count"], 1)
        self.assertNotIn("candidates", identity)
        self.assertEqual(len(identity["terminal"]["ansi"]), 16)
        self.assertEqual(len(identity["terminal"]["ansi_names"]), 16)
        self.assertEqual(len(identity["terminal"]["ansi_roles"]), 16)
        fragment = (self.output / "examples/kitty/neutral-slate.conf").read_text()
        self.assertEqual(identity["schema_version"], 2)
        self.assertEqual(identity["terminal"]["variant"], "balanced-plus")
        self.assertIn("background #000000", fragment)
        self.assertIn("background_opacity 1", fragment)
        self.assertIn("cursor #a6ceff", fragment)
        self.assertIn("selection_background #294e75", fragment)
        self.assertIn("color1 #e76c75", fragment)
        self.assertIn("color2 #99c070", fragment)
        self.assertIn("color3 #deb05c", fragment)
        self.assertIn("color4 #74aae9", fragment)
        self.assertIn("color12 #a7cefc", fragment)
        self.assertNotIn("font_family", fragment)
        design = (self.output / "design/index.html").read_text()
        self.assertIn("Noto Sans", design)
        self.assertIn("MesloLGS Nerd Font", design)
        self.assertIn("bright supplemental violet", design)
        self.assertEqual(design.count('class="ansi-slot"'), 16)
        self.assertEqual(design.count('data-surface-panel='), 4)
        self.assertNotIn("Slate Blue", design)
        self.assertNotIn("Inter Variable", design)
        self.assertFalse((self.output / "assets/fonts/inter.woff2").exists())
        self.assertTrue((self.output / "assets/fonts/noto.woff2").is_file())
        self.assertTrue((self.output / "assets/fonts/noto-medium.woff2").is_file())
        self.assertTrue((self.output / "assets/fonts/noto-semibold.woff2").is_file())
        (self.output / "assets/identity.css").write_text(":root{--bg:red}")
        with self.assertRaisesRegex(ValueError, "generated appearance"):
            builder.validate(self.output)

    def test_native_theme_examples_are_bound_to_the_canonical_identity(self):
        manifest = json.loads((ROOT / "examples/manifest.json").read_text())
        records = [item for item in manifest["files"] if item["path"].startswith("examples/theme/")]
        self.assertEqual(len(records), 9)
        identity = json.loads((ROOT / "design/identity.json").read_text())
        digest = hashlib.sha256((ROOT / "design/identity.json").read_bytes()).hexdigest()
        self.assertEqual({item["identity_sha256"] for item in records}, {digest})
        self.assertIn("not a deployed artifact", " ".join(item.get("notes", "") for item in records))
        stale = [dict(item) for item in records]
        stale[0]["identity_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "stale identity association"):
            builder.validate_identity_associations(stale)
        self.assertEqual(identity["selected_candidate"], "neutral-slate")
        builder.build(self.output)
        public_manifest = json.loads((self.output / "examples/manifest.json").read_text())
        self.assertEqual(len([item for item in public_manifest["files"] if item["path"].startswith("examples/theme/")]), 9)

    def test_contrast_study_keeps_the_selected_identity_and_isolates_black_only(self):
        builder.build(self.output)
        study = json.loads((self.output / "data/contrast-study.json").read_text())
        identity = json.loads((self.output / "data/identity.json").read_text())
        self.assertEqual(study["status"], "comparison")
        self.assertEqual(study["selected_terminal"], "black-balanced-plus")
        self.assertEqual(study["baseline_sha256"], hashlib.sha256((ROOT / study["baseline_source"]).read_bytes()).hexdigest())
        current = study["baseline"]["terminal"]
        black = study["baseline"]["terminal_on_black"]
        balanced, balanced_plus, rich, vivid = study["terminal_variants"]
        self.assertEqual({key for key in current if current[key] != black[key]}, {"id", "name", "background"})
        self.assertEqual(black["background"], "#000000")
        self.assertEqual(vivid["background"], "#000000")
        self.assertEqual(vivid["foreground"], current["foreground"])
        self.assertEqual(len(vivid["ansi"]), 16)
        self.assertEqual(balanced["background"], "#000000")
        self.assertEqual(balanced["foreground"], current["foreground"])
        self.assertEqual(len(balanced["ansi"]), 16)
        for slot in range(1, 7):
            self.assertGreaterEqual(builder.contrast_ratio(balanced["ansi"][slot], "#000000"), 4.5)
            self.assertGreater(builder.contrast_ratio(balanced["ansi"][slot], balanced["ansi"][slot + 8]), builder.contrast_ratio(current["ansi"][slot], current["ansi"][slot + 8]))
        for model in (balanced_plus, rich):
            self.assertEqual(model["background"], balanced["background"])
            self.assertEqual(model["foreground"], balanced["foreground"])
            self.assertEqual(len(model["ansi"]), 16)
            for slot in range(1, 7):
                self.assertGreaterEqual(builder.contrast_ratio(model["ansi"][slot], "#000000"), 4.5)
                self.assertGreaterEqual(builder.contrast_ratio(model["ansi"][slot], model["ansi"][slot + 8]), 1.45)
        self.assertEqual(identity["direction"]["colors"]["surface"], "#1b1d1f")
        self.assertEqual(identity["terminal"]["colors"]["background"], "#000000")
        self.assertEqual(identity["terminal"]["ansi"], balanced_plus["ansi"])
        fragment = (self.output / "examples/kitty/neutral-slate.conf").read_text()
        self.assertIn("background #000000", fragment)
        study["terminal_variants"][0]["background"] = "#111111"
        (self.output / "data/contrast-study.json").write_text(json.dumps(study))
        with self.assertRaisesRegex(ValueError, "contrast study differs"):
            builder.validate(self.output)

    def test_contrast_study_rejects_a_changed_selected_baseline(self):
        identity = builder.working_identity()
        identity["source_sha256"] = "0" * 64
        with patch.object(builder, "working_identity", return_value=identity):
            with self.assertRaisesRegex(ValueError, "reviewed baseline"):
                builder.contrast_study()

    def test_portable_review_keeps_links_valid_without_the_project_mount(self):
        builder.build(self.output, portable=True)
        text = (self.output / "design/index.html").read_text()
        self.assertIn('href="../assets/identity.css"', text)
        self.assertIn('href="../recipes/terminal/"', text)
        self.assertIn('href="../recipes/appearance/"', text)
        self.assertIn('href="https://linux.byebyebryan.com/design/"', text)
        tour = (self.output / "tour/index.html").read_text()
        self.assertIn('poster="../assets/demo-daily-controls-800.png"', tour)
        self.assertIn('src="../assets/demo-daily-controls-800.mp4"', tour)
        self.assertIn('href="../assets/demo-daily-controls-800.mp4#t=34"', tour)
        self.assertIn('href="../docs/planning/daily-controls-capture-20261230.md"', tour)
        self.assertIn('poster="../assets/demo-desktop-sidebar-800.png"', tour)
        self.assertIn('src="../assets/demo-desktop-sidebar-800.mp4"', tour)
        self.assertIn('href="../assets/demo-desktop-sidebar-800.mp4"', tour)
        self.assertIn('href="../docs/planning/swaync-reference-sync-20261107.md"', tour)
        self.assertIn('href="../tools/vm/desktop/wlr-compat/README.md"', tour)
        self.assertIn('href="https://linux.byebyebryan.com/tour/"', tour)
        archive = (self.output / "tour/earlier/index.html").read_text()
        self.assertIn('poster="../../assets/demo-overview.png"', archive)
        self.assertIn('src="../../assets/demo-overview.mp4"', archive)
        self.assertIn('href="../../assets/demo-overview.mp4"', archive)
        self.assertIn('href="../"', archive)
        for path in ("docs/planning/desktop-demonstration-receipt.md", "tools/vm/desktop/wlr-compat/README.md"):
            self.assertTrue((self.output / path).is_file(), path)

    def test_portable_native_media_rewrites_and_validates_source_fallback_and_poster(self):
        media_paths = {"assets/demo-terminal.mp4", "assets/demo-terminal.png"}
        self.assertTrue(media_paths <= builder.public_files())
        source = f'''<video poster="{builder.BASE}assets/demo-terminal.png"><source src="{builder.BASE}assets/demo-terminal.mp4" type="video/mp4"><a href="{builder.BASE}assets/demo-terminal.mp4"><img src="{builder.BASE}assets/demo-terminal.png" alt="Native sample"></a></video><link rel="canonical" href="{builder.SITE}tour/">'''
        portable = builder.portable_links(source, "tour")
        self.assertIn('poster="../assets/demo-terminal.png"', portable)
        self.assertIn('src="../assets/demo-terminal.mp4"', portable)
        self.assertIn('href="../assets/demo-terminal.mp4"', portable)
        self.assertIn('src="../assets/demo-terminal.png"', portable)
        self.assertIn(f'href="{builder.SITE}tour/"', portable)
        self.assertNotRegex(portable, r'(?:href|poster|src)="/assets/demo-terminal')
        page = builder.Page(portable)
        media_links = [target for target in page.links if "demo-terminal." in target]
        self.assertCountEqual(media_links, [
            "../assets/demo-terminal.png",
            "../assets/demo-terminal.mp4",
            "../assets/demo-terminal.mp4",
            "../assets/demo-terminal.png",
        ])
        for target in media_links:
            url = builder.urlsplit(builder.urljoin(builder.SITE + "tour/", target))
            destination = builder.unquote(url.path[len(builder.BASE):])
            self.assertIn(destination, builder.public_files())

    def test_terminal_and_utility_recipes_export_pinned_sources_and_isolated_check(self):
        builder.build(self.output)
        terminal = (self.output / "recipes/terminal/index.html").read_text()
        utilities = (self.output / "recipes/desktop-utilities/index.html").read_text()
        self.assertIn("zsh-neutral-slate", terminal)
        self.assertIn("does not edit", terminal)
        self.assertIn("UDisks2", utilities)
        self.assertIn("desktop-lock.service", utilities)
        for relative in (
            "examples/terminal/fetch.py",
            "examples/terminal/init.zsh",
            "examples/terminal/pins.json",
            "examples/terminal/THIRD_PARTY_NOTICES.md",
            "examples/desktop/desktop-session-menu",
            "examples/desktop/niri-plus-network.desktop",
            "examples/desktop/power.toml.example",
            "scripts/check-terminal.py",
        ):
            self.assertTrue((self.output / relative).is_file(), relative)
        manifest = json.loads((self.output / "examples/manifest.json").read_text())
        metadata = json.loads((ROOT / "components/metadata.json").read_text())
        terminal_exports = {item["path"] for item in metadata["exports"] if item["path"].startswith("examples/terminal/")}
        self.assertEqual({item["path"] for item in manifest["files"] if item["path"].startswith("examples/terminal/")}, terminal_exports)
        self.assertIn("scripts/check-terminal.py", {item["path"] for item in manifest["files"]})

    def test_old_slate_blue_terminal_example_remains_a_historical_file(self):
        builder.build(self.output)
        historical = (self.output / "examples/kitty/slate-blue.conf").read_text()
        self.assertIn("Slate Blue - appearance proposal, not deployed", historical)
        self.assertIn("background #202326", historical)
        self.assertIn("color4 #83b8f5", historical)

    def test_nonempty_output_is_preserved(self):
        self.output.mkdir()
        recovery = self.output / "recovery.txt"
        recovery.write_text("keep this")
        with self.assertRaisesRegex(ValueError, "empty"):
            builder.build(self.output)
        self.assertEqual(recovery.read_text(), "keep this")

    def test_personal_notes_have_not_been_embedded_in_examples(self):
        manifest = json.loads((ROOT / "examples/manifest.json").read_text())
        for item in manifest["files"]:
            text = (ROOT / item["path"]).read_text()
            self.assertNotIn("/home/bryan", text)
            self.assertNotIn("tmux-observer-desktop", text)
            self.assertNotIn("honor-xdg-activation-with-invalid-serial", text)


if __name__ == "__main__":
    unittest.main()
