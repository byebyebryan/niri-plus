import hashlib
import importlib.util
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load_script(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builder = load_script("bryan_linux_component_builder", "build-components.py")
exporter = load_script("bryan_linux_component_exporter", "export-components.py")
TEST_COMMIT = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
appearance_spec = importlib.util.spec_from_file_location(
    "bryan_linux_public_appearance_renderer", ROOT / "components/appearance/render.py"
)
appearance = importlib.util.module_from_spec(appearance_spec)
appearance_spec.loader.exec_module(appearance)
merge_spec = importlib.util.spec_from_file_location(
    "bryan_linux_public_ini_merge", ROOT / "components/appearance/ini_merge.py"
)
ini_merge = importlib.util.module_from_spec(merge_spec)
merge_spec.loader.exec_module(ini_merge)


class ComponentContracts(unittest.TestCase):
    def archive(self, directory, name="archive"):
        return builder.build_archive(Path(directory) / name, TEST_COMMIT)[0]

    def test_release_files_are_reproducible_and_describe_the_archive(self):
        manifest, payloads = builder.manifest_for(ROOT, TEST_COMMIT)
        # Use an explicit boundary so this still tests the naming change on later releases.
        modern = dict(manifest, version="0.14.0")
        one = builder.release_assets(modern, payloads)
        self.assertEqual(one, builder.release_assets(modern, payloads))
        name = "bryan-linux-components-0.14.0.tar.gz"
        self.assertEqual(set(one), {name, "manifest.json", "dependencies.json", "SHA256SUMS"})
        with tarfile.open(fileobj=io.BytesIO(one[name]), mode="r:gz") as archive:
            self.assertEqual(archive.extractfile("manifest.json").read(), one["manifest.json"])
        dependencies = json.loads(one["dependencies.json"])
        self.assertEqual(dependencies["source_commit"], TEST_COMMIT)
        self.assertEqual(dependencies["modules"], modern["modules"])
        self.assertEqual(dependencies["shell_pins"], json.loads(payloads["components/shell/pins.json"]))
        expected = {key: hashlib.sha256(data).hexdigest() for key, data in one.items() if key != "SHA256SUMS"}
        self.assertEqual({key: digest for digest, key in
                          (line.split("  ") for line in one["SHA256SUMS"].decode().splitlines())}, expected)
        previous = builder.release_assets(dict(manifest, version="0.13.1"), payloads)
        self.assertEqual(set(previous), {"niri-plus-components-0.13.1.tar.gz"})

    def test_archive_is_deterministic_and_manifest_hashes_every_member(self):
        with tempfile.TemporaryDirectory(prefix="bryan-linux-components-") as temporary:
            root = Path(temporary)
            first = self.archive(root, "first")
            second = self.archive(root, "second")
            self.assertEqual(first.read_bytes(), second.read_bytes())
            # The 64-file source bundle includes the Power, Display and
            # System launchers and their control modules (about 161 KiB).
            self.assertLess(first.stat().st_size, 168 * 1024)

            with tarfile.open(first, "r:gz") as archive:
                members = archive.getmembers()
                names = [member.name for member in members]
                self.assertEqual(names[0], "manifest.json")
                self.assertEqual(names[1:], sorted(names[1:]))
                self.assertTrue(all(member.isfile() for member in members))
                self.assertTrue(all(member.uid == member.gid == member.mtime == 0 for member in members))
                manifest = json.load(archive.extractfile("manifest.json"))
                metadata = json.loads(subprocess.check_output(
                    ["git", "show", f"{TEST_COMMIT}:components/metadata.json"], cwd=ROOT,
                ))
                self.assertEqual(manifest["schema_version"], 1)
                self.assertEqual(manifest["api_version"], 1)
                self.assertEqual(manifest["version"], metadata["version"])
                self.assertEqual(manifest["source_commit"], TEST_COMMIT)
                self.assertIn("desktop", manifest["modules"])
                self.assertIn("shell", manifest["modules"])
                self.assertIn("appearance", manifest["modules"])
                self.assertIn("prerequisites", manifest["modules"]["desktop"])
                self.assertIn("prerequisites", manifest["modules"]["shell"])
                self.assertIn("prerequisites", manifest["modules"]["appearance"])

                entries = {item["path"]: item for item in manifest["files"]}
                self.assertEqual(set(names[1:]), set(entries))
                declared = {item["path"]: item["module"] for item in metadata["files"]}
                self.assertEqual(set(entries), set(declared))
                for module in manifest["modules"]:
                    self.assertTrue(any(item["module"] == module for item in entries.values()), module)
                for member in members[1:]:
                    entry = entries[member.name]
                    self.assertEqual(entry["module"], declared[member.name])
                    data = archive.extractfile(member).read()
                    self.assertEqual(hashlib.sha256(data).hexdigest(), entry["sha256"])
                    self.assertEqual(member.mode, entry["mode"])
                    self.assertIn(entry["mode"], (420, 493))
                    self.assertNotIn(b"/home/", data)
                    self.assertNotIn(b".codex", data)

    def test_builder_uses_requested_commit_inventory_bytes_and_modes(self):
        with tempfile.TemporaryDirectory(prefix="bryan-linux-explicit-inputs-") as temporary:
            base = Path(temporary)
            source = base / "source"
            listed = source / "components/desktop/bin/listed"
            listed.parent.mkdir(parents=True)
            listed.write_text("listed $Format:%H$\n")
            (listed.parent / "tracked-unlisted").write_text("outside inventory\n")
            (source / ".gitattributes").write_text(
                "components/metadata.json export-ignore\n"
                "components/desktop/bin/listed export-subst\n"
            )
            metadata = {
                "version": "0.1.0",
                "modules": {"desktop": {"prerequisites": ["fixture"]}},
                "files": [{"path": "components/desktop/bin/listed", "module": "desktop"}],
                "exports": [],
                "appearance_exports": [],
            }
            metadata_path = source / "components/metadata.json"
            metadata_path.write_text(json.dumps(metadata))

            def git(*args):
                return subprocess.check_output([
                    "git", "-c", "user.name=Archive Test", "-c", "user.email=test@example.invalid",
                    "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args,
                ], cwd=source, text=True).strip()

            git("init", "-q")
            git("add", ".gitattributes", "components")
            git("update-index", "--chmod=+x", "components/desktop/bin/listed")
            git("commit", "-qm", "Older release")
            release = git("rev-parse", "HEAD")

            listed.write_text("newer bytes\n")
            metadata["version"] = "0.2.0"
            metadata_path.write_text(json.dumps(metadata))
            git("add", "components/metadata.json", "components/desktop/bin/listed")
            git("update-index", "--chmod=-x", "components/desktop/bin/listed")
            git("commit", "-qm", "Newer checkout")
            listed.unlink()
            (listed.parent / "untracked-cache").write_text("worktree only\n")

            result = builder.build_archive(base / "output", release, root=source)[0]
            self.assertEqual(result.name, "niri-plus-components-0.1.0.tar.gz")
            with tarfile.open(result, "r:gz") as archive:
                self.assertEqual([member.name for member in archive.getmembers()], [
                    "manifest.json", "components/desktop/bin/listed"
                ])
                manifest = json.load(archive.extractfile("manifest.json"))
                self.assertEqual(manifest["source_commit"], release)
                member = archive.getmember("components/desktop/bin/listed")
                self.assertEqual(member.mode, 0o755)
                self.assertEqual(archive.extractfile(member).read(), b"listed $Format:%H$\n")

    def test_cli_reproduces_published_archive_from_release_commit(self):
        catalog = json.loads((ROOT / "data/component-releases.json").read_text())["releases"]
        release = next(entry for entry in catalog if entry["version"] == "0.10.0")
        with tempfile.TemporaryDirectory(prefix="bryan-linux-0100-reproduction-") as temporary:
            result = subprocess.run([
                sys.executable, str(ROOT / "scripts/build-components.py"),
                "--output", temporary, "--source-commit", release["source_commit"],
            ], cwd=ROOT, text=True, check=True, capture_output=True)
            receipt = json.loads(result.stdout)
            self.assertEqual(receipt["sha256"], release["archive_sha256"])
            with tarfile.open(receipt["archive"], "r:gz") as archive:
                digest = hashlib.sha256(archive.extractfile("manifest.json").read()).hexdigest()
            self.assertEqual(digest, release["manifest_sha256"])

    def test_extracted_bundle_renderer_cli_uses_only_its_manifest(self):
        with tempfile.TemporaryDirectory(prefix="bryan-linux-renderer-bundle-") as temporary:
            base = Path(temporary)
            bundle = self.archive(base)
            extracted = base / "extracted"
            extracted.mkdir()
            with tarfile.open(bundle, "r:gz") as archive:
                for member in archive.getmembers():
                    relative = Path(member.name)
                    self.assertFalse(relative.is_absolute())
                    self.assertNotIn("..", relative.parts)
                    target = extracted / relative
                    if member.isdir():
                        target.mkdir(parents=True, exist_ok=True)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(archive.extractfile(member).read())

            identity = base / "identity.json"
            identity.write_bytes((ROOT / "design/identity.json").read_bytes())
            api = runpy.run_path(str(extracted / "components/appearance/render.py"))
            self.assertTrue(callable(api["render"]))
            self.assertTrue(callable(api["derive_sddm_theme"]))
            output = base / "derived"
            command = [
                sys.executable,
                str(extracted / "components/appearance/render.py"),
                "--identity", str(identity),
                "--output", str(output),
            ]
            subprocess.run(command, check=True, capture_output=True, text=True)
            receipt = json.loads((output / "manifest.json").read_text())
            self.assertEqual(receipt["renderer_version"], json.loads((extracted / "manifest.json").read_text())["version"])
            self.assertEqual(receipt["identity_sha256"], hashlib.sha256(identity.read_bytes()).hexdigest())
            self.assertEqual(set(receipt["code_sha256"]), {
                "components/appearance/__init__.py",
                "components/appearance/ini_merge.py",
                "components/appearance/render.py",
                "components/appearance/sddm.py",
            })
            self.assertEqual({item["path"] for item in receipt["files"]}, set(appearance.render(json.loads(identity.read_text()))))
            for record in receipt["files"]:
                data = (output / record["path"]).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(), record["sha256"])

    def test_bad_commit_and_nonempty_output_are_rejected(self):
        with tempfile.TemporaryDirectory(prefix="bryan-linux-components-errors-") as temporary:
            output = Path(temporary) / "output"
            with self.assertRaisesRegex(ValueError, "full lowercase 40-character"):
                builder.build_archive(output, "not-a-commit")
            tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=ROOT, text=True).strip()
            with self.assertRaisesRegex(ValueError, "must identify a Git commit object"):
                builder.build_archive(output, tree)
            self.assertFalse(output.exists())
            output.mkdir()
            (output / "keep").write_text("preserve\n")
            with self.assertRaisesRegex(ValueError, "new or empty directory"):
                builder.build_archive(output, TEST_COMMIT)
            self.assertEqual((output / "keep").read_text(), "preserve\n")

    def test_generated_exports_are_repeatable_and_use_one_readiness_source(self):
        first = exporter.render(ROOT)
        second = exporter.render(ROOT)
        self.assertEqual(first, second)
        self.assertEqual(exporter.update(ROOT, write=False), [])

        metadata = json.loads((ROOT / "components/metadata.json").read_text())
        ready = [item for item in metadata["exports"] if item["path"].endswith("desktop-session-ready")]
        self.assertEqual(len(ready), 2)
        self.assertEqual({item["component"] for item in ready}, {"components/desktop/bin/desktop-session-ready"})
        self.assertEqual(first[ready[0]["path"]], first[ready[1]["path"]])

        manifest = json.loads(first["examples/manifest.json"])
        records = {item["path"]: item for item in manifest["files"]}
        for item in ready:
            record = records[item["path"]]
            self.assertTrue(record["generated"])
            self.assertEqual(record["generated_by"], "scripts/export-components.py")
            self.assertEqual(record["generated_from"], "components/desktop/bin/desktop-session-ready")
            self.assertEqual(record["module"], "desktop")

        shell_exports = [item for item in metadata["exports"] if item["path"].startswith("examples/terminal/")]
        shell_sources = {item["path"] for item in metadata["files"] if item["module"] == "shell"}
        self.assertEqual({item["component"] for item in shell_exports}, shell_sources)
        for item in shell_exports:
            record = records[item["path"]]
            self.assertEqual(record["module"], "shell")
            self.assertEqual(record["source"], "Bryan’s Linux shell component module")

        appearance_exports = metadata["appearance_exports"]
        self.assertEqual({item["path"] for item in appearance_exports}, {
            "examples/theme/NeutralSlate.colors",
            "examples/theme/gtklock.css",
            "examples/theme/neutral-slate.rasi",
            "examples/theme/niri-neutral-slate.kdl",
            "examples/theme/qt5-palette.conf",
            "examples/theme/qt6-palette.conf",
            "examples/theme/swaync.css",
            "examples/kitty/neutral-slate.conf",
            "examples/theme/controls-appearance.json",
            "examples/theme/bryan-linux-controls.rasi",
        })
        for item in appearance_exports:
            record = records[item["path"]]
            self.assertTrue(record["generated"])
            self.assertEqual(record["module"], "appearance")
            self.assertEqual(record["generated_by"], "scripts/export-components.py")
            self.assertEqual(record["generated_from"], f"components/appearance/render.py#{item['artifact']}")
            self.assertEqual(record["source"], "Bryan’s Linux appearance component module")
            self.assertEqual(record["identity_sha256"], hashlib.sha256((ROOT / "design/identity.json").read_bytes()).hexdigest())

        helper = next(item for item in metadata["exports"] if item["path"] == "examples/login/derive-theme.py")
        self.assertEqual(helper["component"], "components/appearance/sddm.py")
        self.assertEqual(first[helper["path"]], (ROOT / helper["component"]).read_bytes())
        self.assertEqual(records[helper["path"]]["module"], "appearance")

    def test_appearance_renderer_reproduces_current_public_snapshots(self):
        identity = json.loads((ROOT / "design/identity.json").read_text())
        artifacts = appearance.render(identity)
        snapshots = {
            "NeutralSlate.colors": "examples/theme/NeutralSlate.colors",
            "gtklock.css": "examples/theme/gtklock.css",
            "neutral-slate.rasi": "examples/theme/neutral-slate.rasi",
            "niri-neutral-slate.kdl": "examples/theme/niri-neutral-slate.kdl",
            "qt5-palette.conf": "examples/theme/qt5-palette.conf",
            "qt6-palette.conf": "examples/theme/qt6-palette.conf",
            "swaync.css": "examples/theme/swaync.css",
            "kitty-neutral-slate.conf": "examples/kitty/neutral-slate.conf",
        }
        for artifact, relative in snapshots.items():
            with self.subTest(artifact=artifact):
                self.assertEqual((ROOT / relative).read_bytes(), artifacts[artifact].encode("utf-8"))

        self.assertEqual(
            artifacts["kitty-native-suffix.conf"].splitlines()[0],
            "# Neutral Slate / Balanced+ terminal; independent of desktop surface colors.",
        )
        fonts = json.loads(artifacts["fonts.json"])
        self.assertEqual(fonts["ui_font"], "Noto Sans")
        self.assertEqual(fonts["mono_font"], "MesloLGS Nerd Font")
        roles = json.loads(artifacts["roles.json"])
        self.assertEqual(roles["candidate"], "neutral-slate")
        selected = next(candidate for candidate in identity["candidates"] if candidate["id"] == "neutral-slate")
        self.assertEqual(roles["colors"], selected["colors"])
        compact_identity = {
            "schema_version": 2,
            "status": "selected design",
            "selected_candidate": "neutral-slate",
            "direction": selected,
            "shared": identity["shared"],
            "terminal": identity["terminal"],
        }
        self.assertEqual(appearance.render(compact_identity), artifacts)

    def test_optional_workspace_background_roles_preserve_legacy_and_stay_scoped(self):
        original_path = ROOT / "design/history/neutral-slate-pre-black-workspace.json"
        original = json.loads(original_path.read_text())
        legacy_artifacts = appearance.render(original)
        # Preserve the original golden bytes after accounting for exactly the
        # two branding differences in the current renderer.
        normalized = legacy_artifacts.copy()
        normalized["niri-plus-controls.rasi"] = normalized.pop("bryan-linux-controls.rasi")
        normalized["kitty-neutral-slate.conf"] = normalized["kitty-neutral-slate.conf"].replace(
            "# Bryan’s Linux / Neutral Slate", "# Niri Plus / Neutral Slate", 1
        )
        fingerprint = hashlib.sha256()
        for name, data in sorted(normalized.items()):
            fingerprint.update(name.encode() + b"\0" + data.encode() + b"\0")
        self.assertEqual(
            fingerprint.hexdigest(),
            "7dfe614e4b623addf48e64c9af46531d9a4e9617a4cee57fe8fe69894a757be8",
        )

        updated = json.loads(json.dumps(original))
        selected = next(candidate for candidate in updated["candidates"] if candidate["id"] == "neutral-slate")
        selected["colors"]["workspace_background"] = "#000000"
        selected["colors"]["overview_background"] = "#000000"
        artifacts = appearance.render(updated)
        niri = artifacts["niri-neutral-slate.kdl"]
        self.assertIn('overview {\n    backdrop-color "#000000"\n}\n\n', niri)
        self.assertIn('layout {\n    background-color "#000000"\n', niri)
        css = artifacts["identity.css"]
        self.assertIn("--workspace-background:#000000", css)
        self.assertIn("--overview-background:#000000", css)

        changed = {name for name in legacy_artifacts if legacy_artifacts[name] != artifacts[name]}
        self.assertEqual(changed, {
            "controls-appearance.json",
            "identity.css",
            "niri-neutral-slate.kdl",
            "roles.json",
            "theme.json",
        })

        for role in ("workspace_background", "overview_background"):
            with self.subTest(role=role):
                identity = json.loads(json.dumps(original))
                selected = next(candidate for candidate in identity["candidates"] if candidate["id"] == "neutral-slate")
                selected["colors"][role] = "#000000"
                single_role = appearance.render(identity)
                niri = single_role["niri-neutral-slate.kdl"]
                css = single_role["identity.css"]
                if role == "workspace_background":
                    self.assertIn('background-color "#000000"', niri)
                    self.assertNotIn("overview {", niri)
                    self.assertIn("--workspace-background:#000000", css)
                    self.assertNotIn("--overview-background:", css)
                else:
                    self.assertIn('backdrop-color "#000000"', niri)
                    self.assertIn('background-color "#111213"', niri)
                    self.assertIn("--overview-background:#000000", css)
                    self.assertNotIn("--workspace-background:", css)

    def test_optional_workspace_background_roles_reject_invalid_colors(self):
        original = json.loads((ROOT / "design/history/neutral-slate-pre-black-workspace.json").read_text())
        for role in ("workspace_background", "overview_background"):
            for value in ("#00000", "#gg0000", "#00000000", 0, None):
                with self.subTest(role=role, value=value):
                    identity = json.loads(json.dumps(original))
                    selected = next(candidate for candidate in identity["candidates"] if candidate["id"] == "neutral-slate")
                    selected["colors"][role] = value
                    with self.assertRaisesRegex(ValueError, "invalid optional desktop background colors"):
                        appearance.render(identity)

    def test_sddm_derivation_returns_marker_free_immutable_core(self):
        identity = json.loads((ROOT / "design/identity.json").read_text())
        with tempfile.TemporaryDirectory(prefix="bryan-linux-sddm-source-") as temporary:
            source = Path(temporary) / "upstream"
            source.mkdir()
            (source / "Main.qml").write_text('color: "#1e1e2e"\nerror: "#f38ba8"\n')
            (source / "UserField.qml").write_text("  horizontalAlignment: Text.AlignHCenter\n")
            result = appearance.derive_sddm_theme(source, identity)
            again = appearance.derive_sddm_theme(source, identity)
            self.assertEqual(result, again)
            self.assertEqual(result["name"], "niri-neutral-" + result["sha256"][:12])
            self.assertEqual(len(result["files"]), 3)
            self.assertNotIn(".bryan-linux-theme.json", result["files"])
            self.assertIn(b"#202020", result["files"]["Main.qml"])
            self.assertIn(b"placeholderTextColor: \"#999999\"", result["files"]["UserField.qml"])
            self.assertEqual((source / "Main.qml").read_text(), 'color: "#1e1e2e"\nerror: "#f38ba8"\n')

    def test_public_sddm_helper_runs_standalone_outside_checkout(self):
        raw_identity = json.loads((ROOT / "design/identity.json").read_text())
        selected = next(candidate for candidate in raw_identity["candidates"] if candidate["id"] == "neutral-slate")
        compact_identity = {
            "schema_version": 2,
            "status": "selected design",
            "selected_candidate": "neutral-slate",
            "source": "data/identity.json",
            "shared": raw_identity["shared"],
            "direction": selected,
            "terminal": raw_identity["terminal"],
        }
        with tempfile.TemporaryDirectory(prefix="bryan-linux-standalone-greeter-") as temporary:
            base = Path(temporary)
            isolated = base / "downloaded"
            isolated.mkdir()
            helper = isolated / "derive-theme.py"
            helper.write_bytes((ROOT / "examples/login/derive-theme.py").read_bytes())
            identity_path = isolated / "identity.json"
            identity_path.write_text(json.dumps(compact_identity))
            source = base / "upstream"
            source.mkdir()
            (source / "Main.qml").write_text('color: "#1e1e2e"\nerror: "#f38ba8"\n')
            (source / "PasswordField.qml").write_text("  horizontalAlignment: Text.AlignHCenter\n")
            output = base / "preview"
            subprocess.run(
                [sys.executable, str(helper), str(source), str(output), "--identity", str(identity_path)],
                check=True,
                capture_output=True,
                text=True,
                cwd=base,
            )
            themes = list(output.iterdir())
            self.assertEqual(len(themes), 1)
            theme = themes[0]
            marker = json.loads((theme / ".bryan-linux-theme.json").read_text())
            self.assertEqual(marker["owner"], "bryan-linux-example")
            self.assertEqual(theme.name, "niri-neutral-" + marker["sha256"][:12])
            self.assertEqual(len([path for path in theme.rglob("*") if path.is_file()]), 4)
            self.assertIn("Font=Noto Sans\nFontSize=11\n", (theme / "theme.conf.user").read_text())

    def test_ini_merge_api_and_managed_globals_bridge(self):
        source = (
            "# retained\n[General]\nColorScheme=old\nfont=old\n"
            "ColorScheme=duplicate\nunmanaged=keep\n[Other]\nvalue=stay\n"
        )
        managed = {
            "General": {"ColorScheme": "NeutralSlate", "font": "Noto Sans,11"},
            "Colors:View": {"ForegroundNormal": "239,239,236"},
        }
        expected = (
            "# retained\n[General]\nColorScheme=NeutralSlate\nfont=Noto Sans,11\n"
            "unmanaged=keep\n[Other]\nvalue=stay\n\n[Colors:View]\n"
            "ForegroundNormal=239,239,236\n"
        )
        self.assertEqual(ini_merge.merge_ini(source, managed), expected)
        self.assertNotIn("from __future__", (ROOT / "components/appearance/ini_merge.py").read_text())

        bridge = (
            "from pathlib import Path\n"
            f"managed={managed!r}\n"
            f"exec(compile(Path({str(ROOT / 'components/appearance/ini_merge.py')!r}).read_text(), "
            "'components/appearance/ini_merge.py', 'exec'))\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", bridge],
            input=source,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(result.stdout, expected)

    def test_portable_unit_urls_are_preserved_as_authored_profiles(self):
        generated = exporter.render(ROOT)
        self.assertNotIn("examples/session/desktop-lock.service", generated)
        self.assertNotIn("examples/clipboard/clipboard-history@.service", generated)
        self.assertIn("examples/session/profiles/minimal-niri/desktop-lock.service", generated)
        self.assertIn("examples/clipboard/profiles/minimal-niri/clipboard-history@.service", generated)
        self.assertIn("ExecStart=/usr/bin/gtklock --daemonize\n", generated["examples/session/profiles/minimal-niri/desktop-lock.service"].decode())
        self.assertIn("cliphist store\n", generated["examples/clipboard/profiles/minimal-niri/clipboard-history@.service"].decode())


if __name__ == "__main__":
    unittest.main()
