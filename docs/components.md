# Components and source ownership

Bryan’s Linux publishes the shared desktop, appearance and shell code in one
versioned bundle. The [release guide](releases.md) distinguishes current
development, the most recent published controls and the Arch reference.

**Development version 0.14.0** uses the new Bryan’s Linux names. The current
examples follow that source. Use the complete published bundle for a released
installation. Older recordings and installation records use the name Niri Plus.

Use maintained distribution or upstream channels for general dependencies.
Verify the required capabilities and behavior on the target. Identify
component candidates, installed selections and rollbacks by their immutable
release and corresponding archive, manifest and payload hashes.

The selected **published 0.4.3 core bundle** retains the Network/Audio/Bluetooth
controls, shell and workspace/overview roles from 0.4.1. It adds the matching
SwayNC information/sidebar appearance. Its exact input inventory is frozen in
`components/metadata.json` at the producer revision linked below. Current
checkout exports can belong to later optional releases; they do not change the
numbered reference selection.
See the [release and installation recipe](recipes/rofi-controls.md) and
[implementation receipt](planning/rofi-controls-implementation-receipt.md).
Components 0.4.3 and the SwayNC fork are selected through chezmoi on each
managed host. The [2026-11-07 delivery record](../data/history/setup-20261107.json)
documents package 18 on Carbon, Starship and Snap. The [2026-11-14 record](../data/history/setup-20261114.json)
documents stable package 20 on Starship and Snap. The Carbon rollout on
2026-11-18 verified its installed package, active service and source adoption.
The [current host record](../data/setup.json) covers both dates and the scope of
the checks.

Direct-control desktop-entry downloads live under
`examples/desktop/direct-controls/`; the existing entries are frozen 0.3.1
baseline/recovery examples. Downloadable wrappers require the complete sibling
`lib/bryan_linux_controls` package in 0.14. Older releases use `lib/niri_plus_controls`.

## Arch reference qualification

The numbered Arch install selects components 0.4.3 and SwayNC 0.12.6-20
from fork release 2. The [package-20 supplement](planning/swaync-reference-release2-20261114.md)
passed on 2026-11-15 on a copy of the qualified guest checkpoint. It covered
login, the panel and Do Not Disturb, history retention, actions and cold boot.
A full install replay, suspend, controlled physical-device and multi-output
checks remain open for package 20.

The [package-18 qualification](planning/reference-qualification-20261108.md)
covers the numbered 0.4.3/SwayNC 0.12.6-18 install from an untouched, already
installed Arch base and 21 routine native task groups across that replay and
its checkpoint-copy supplements. The VM returned from kernel suspend and
failed to recover the graphical session. Bryan waived that check as a blocker
for the package-18 qualification.

The earlier [package-17 sync receipt](planning/swaync-reference-sync-20261107.md)
records its scoped checks and native captures. The package-18 pin reset kept
the package-17 runtime paths byte-identical (`src/`, `data/`, `meson.build`,
`meson_options.txt`, `man/`). The [0.4.1 replay receipt](planning/black-workspace-receipt.md#fresh-arch-reference)
and [0.4.1 setup guide](https://github.com/byebyebryan/bryan-linux/blob/4672016e7cfe4f4631b67209636b0720e9068784/docs/setup-agent.md)
retain their original selection.

## Public source and example map

| Module | Canonical source in the 0.4.3 reference bundle | Public examples and downloads | Consumer boundary |
| --- | --- | --- | --- |
| Desktop | [`components/desktop/`](https://github.com/byebyebryan/bryan-linux/tree/07cf4a393314c195ace7e66d162f21d3a2f73136/components/desktop) | [`desktop-session-ready`](../examples/desktop/desktop-session-ready), [`notify-volume`](../examples/feedback/notify-volume), and [`desktop-power`](../examples/session/desktop-power) | Chezmoi supplies host admission, power policy, package choices and existing service wiring. The two session-readiness downloads come from one source. |
| Shell | [`components/shell/`](https://github.com/byebyebryan/bryan-linux/tree/07cf4a393314c195ace7e66d162f21d3a2f73136/components/shell) | The [Zsh starter](../examples/terminal/zshrc), [init module](../examples/terminal/init.zsh), and [opt-in fetcher](../examples/terminal/fetch.py) | Chezmoi keeps the personal startup shim, SDK and tool setup, local defaults and history/cache paths. The shared shell also works headlessly without Niri or Wayland. |
| Appearance | [`components/appearance/`](https://github.com/byebyebryan/bryan-linux/tree/07cf4a393314c195ace7e66d162f21d3a2f73136/components/appearance) | The [Rofi theme](../examples/theme/neutral-slate.rasi), [SwayNC stylesheet](../examples/theme/swaync.css), [Kitty fragment](../examples/kitty/neutral-slate.conf), and standalone [SDDM preview helper](../examples/login/derive-theme.py) | Chezmoi selects the identity and native keys, merges owned preferences, selects machines and owns root installation. |

`components/metadata.json` at the [0.4.3 producer revision](https://github.com/byebyebryan/bryan-linux/blob/07cf4a393314c195ace7e66d162f21d3a2f73136/components/metadata.json)
declares the bundle inputs, public exports and module prerequisites. The
generated files keep their existing public paths. Their source and hashes are
recorded in the [example manifest](../examples/manifest.json). Portable profiles
remain authored for their intended audience; historical specimens remain
identified as history. Neither is silently regenerated from a selected native
profile.

The appearance module returns desktop, terminal, font and role outputs from the
schema-2 identity. Its color code and the identity pin are separate inputs. The
SDDM preview helper is a standalone generated file: it can be downloaded and
run with an unpacked pinned theme and identity without the Bryan’s Linux checkout.
The root installer and activation stay with the private consumer.

## Personal and independent owners

Private chezmoi owns Bryan's `.zshrc` integration, personal environment and
policy, host and utility admission, selected native preferences, monitor
matches, device routes, and privileged greeter installation. Shared code is
staged as ordinary files at their existing targets. Shell startup never
downloads or installs the component bundle. The pinned shell dependency fetcher
is an explicit separate operation.

Shell dependency staging pins upstream text separately from the first-party
release. Powerlevel10k can create nine known `.zwc` runtime caches. The private
verifier checks each cache's single-file header and layout, then compares every
loaded byte and mode with a fresh native Zsh compilation. It normalizes only
the validated 0–3 unused alignment bytes at the end of each endian half, and
rejects extra caches or changes to loaded code, metadata or mode. This preserves
upstream cache behavior without embedding third-party files in the component
release.

Established projects keep their implementation and release authority:

| Project | Owns |
| --- | --- |
| [SwayNC fork](https://github.com/byebyebryan/SwayNotificationCenter) | Notification behavior, dashboard widgets, activation, packaging and its own review contract. Bryan’s Linux provides an appearance stylesheet and assembly guidance. |
| Rofi Plus pickers: [SSH](https://github.com/byebyebryan/rofi-ssh-plus), [Tmux](https://github.com/byebyebryan/rofi-tmux-plus), [Agent](https://github.com/byebyebryan/rofi-agent-plus) | Each picker owns its action protocol, launcher arguments and implementation. Bryan’s Linux documents how to connect them to the desktop. |
| [Agent Observer](https://github.com/byebyebryan/agent-observer) and [Mesh Plus](https://github.com/byebyebryan/mesh-plus) | Runtime observation, peer and transport contracts. Desktop admission does not grant routes or move their state into this bundle. |
| [Niri](https://github.com/niri-wm/niri), [Kanshi](https://github.com/emersion/kanshi), [ESP32-RLCD](https://github.com/byebyebryan/esp32-rlcd), and [349d](https://github.com/byebyebryan/esp32-349) | Compositor and output-profile behavior, or independent display and notification-mirror firmware. This repo does not select a machine's monitor matches or hardware routes. |

## Immutable bundle and independent selections

The [0.4.3 SwayNC maintenance backport](https://github.com/byebyebryan/bryan-linux/releases/tag/components-v0.4.3)
adds an opt-in translucent sidebar with matching information and notification
cards. Only the appearance renderer and identity validator change among its
44 runtime payloads; all other 42 match 0.4.2. Its independently pinned identity
and host layout select the new appearance. The [numbered Arch install](#arch-reference-qualification)
uses this bundle with the authored SwayNC profile.

The [release catalog](../data/component-releases.json) records immutable
published tuples independently of the installation reference and recordings.
Historical recordings retain their component tuple and identity source in
[media provenance](../assets/provenance.json), with their capture date and
component version beside the player.

[Components 0.13.1](https://github.com/byebyebryan/bryan-linux/releases/tag/components-v0.13.1)
update 12 controls modules in the 64-file bundle. The other 52 files retain
their bytes and modes from 0.13.0. [Audio](recipes/rofi-controls.md#audio)
asks before changing a default and checks the result of each adjustment.
[Display](recipes/rofi-controls.md#display) restores manual positions on
profile rollback. System can open while a status service is unresponsive.

[Components 0.13.0](https://github.com/byebyebryan/bryan-linux/releases/tag/components-v0.13.0)
add [Power, Display and System](recipes/rofi-controls.md#daily-controls)
and expand Audio to individual streams and Bluetooth headset profiles.
Temporary holds also need the matching `desktop-power` helper. The new
launchers share the direct-control package and existing Rofi appearance.
The 64-file bundle adds 12 files and changes eight from 0.12.0. The
[installation recipe](recipes/rofi-controls.md#install-with-an-agent) selects
the controls separately from the rest of the desktop.

[Components 0.12.0](https://github.com/byebyebryan/bryan-linux/releases/tag/components-v0.12.0)
add selectable
[Wi-Fi and Bluetooth actions](recipes/rofi-controls.md#wi-fi-and-bluetooth-actions)
and confirmed removal of saved networks and paired devices. Compared with
0.11.0, two Python modules are new and eight have changed, all within
`desktop/lib/niri_plus_controls`. Select the complete package and its
launchers together. The numbered Arch installation stays on 0.4.3.

The published optional session screen includes the 0.9.2 visible-countdown fix in the
[unified session screen](recipes/session.md#optional-unified-session-screen).
All six actions execute after their cancellable countdown; Cancel or Escape
returns directly to the desktop. The retained
[manual suspend countdown](recipes/session.md#optional-suspend-countdown) remains available.

[Components 0.11.0](https://github.com/byebyebryan/bryan-linux/releases/tag/components-v0.11.0)
add [optional lid-aware idle suspend](recipes/session.md#optional-battery-timeout-with-the-lid-closed)
to `desktop-power`. The helper reads the closed-lid timeout from personal
policy. Only that helper needs to be selected for this feature. Of the 50
payloads, 47 match 0.10.0 unchanged and the two appearance updates match
the 0.4.3 backport. The numbered install keeps its existing selection.

Published [components 0.10.0](https://github.com/byebyebryan/bryan-linux/releases/tag/components-v0.10.0) add the opt-in
[Close All utility](recipes/desktop-utilities.md#optional-close-all): one
desktop-wide window snapshot followed by ordinary close requests across all
workspaces and outputs. Its new helper and Mod+Shift+Q profile are independent
selections; Mod+Q and the reference starter stay unchanged. The bundle has 50
payloads, retaining the existing 48 from 0.9.3 unchanged. The release catalog
records its immutable adoption tuple; the whole-reference qualification remains
independent.

The 0.9.2 update fixes the rendered countdown without changing its timing.
It changes only `desktop-suspend` among the 48 payloads from 0.9.1; the other
47 payload bytes and modes remain unchanged.

The 0.9.1 update changes only `desktop-suspend` among the 48 payloads from
0.9.0. Reopening restores the chosen action's focus without starting its timer;
no pending request is persisted. The other 47 payload bytes and modes remain
unchanged.

The optional 0.5.0 [manual display-away companion](recipes/away-mode.md) adds a
display-off latch for unattended agent work. It can observe input through
Niri's input-only Wayland notifications without broader device permissions.
The [standalone stager](../scripts/stage-desktop-away.py) verifies the complete
0.5.0 archive but selects only the helper and service, using its separate
[input pin](../tools/reference/away-inputs.json) and the shared
[archive verifier](../scripts/stage-arch-reference.py). Keep the established
0.4.3 core selection for this reference and existing managed consumers; do not replace it with
the full 0.5.0 bundle. Consumer admission is independent of the current 0.4.3
Arch reference and its scoped qualification.

The optional 0.8.1 confirmation is selected independently in the same way. It
changes only `desktop-suspend` and `desktop-session-menu` among the 47 payload
files from 0.7.0. Its temporary GTK 3/GtkLayerShell overlay guards explicitly
adopted manual shortcuts and Session menu actions; idle, physical power-button, and lid policies retain their native
owners. Keep core and optional Away selections independent when adopting only
this helper. Publication does not establish a machine's physical sleep acceptance.

Published **0.9.0** adds the opt-in
[unified session screen](recipes/session.md#optional-unified-session-screen)
and a generated portable Niri binding. It reuses the shared guarded action
path, adds Logout to that screen, separates Display off from Lock, and keeps
legacy invocation available. Its [immutable release](https://github.com/byebyebryan/bryan-linux/releases/tag/components-v0.9.0)
is recorded in the catalog. The session screen and the 0.5.0 Away companion
are independently selectable alongside the [Arch reference](#arch-reference-qualification).

Release 0.8.1 preserves every 0.8.0 payload byte and mode while binding its
manifest to the corrected Git author/committer history. The 0.6.0–0.8.0 tags
also point to identity-corrected commits. Their existing archives and digests
remain unchanged; historical `source_commit` fields record the original archive
manifests, while `identity_corrected_source_commit` identifies the corrected
tag commit. Use 0.8.1 for a current deployment bound to the corrected history.

The [managed-host producer and consumer record](../data/components.json) keeps
the deployed bundle and independently selected identity distinct from the
current Arch reference:

- Version: `0.4.3`, API version `1`, 44 payload files.
- [Release archive](https://github.com/byebyebryan/bryan-linux/releases/download/components-v0.4.3/niri-plus-components-0.4.3.tar.gz)
- Source: [`07cf4a393314c195ace7e66d162f21d3a2f73136`](https://github.com/byebyebryan/bryan-linux/tree/07cf4a393314c195ace7e66d162f21d3a2f73136)
- Archive SHA-256: `146b4d4b81dac3804b5836348045b5b89a8fa3c62719b643a90302da8346d87a`
- Manifest SHA-256: `31a30ac9f11dcb4182e9b0c26e5c33ca741bdb28a2c1a195f298db8ea79dd79b`
- Identity SHA-256: `c4d61361a61dcd900e23c07d01f02ebe6b326529ccd144e86c7460d672ea1e5e`

Adoption can start from a repository clone or from the reviewed release URL and
digests above. A consumer verifies the archive, manifest and every listed file
before staging it. It then selects modules explicitly and reviews their normal
managed targets. The bundle does not contain machine policy, native credentials,
third-party source trees or personal host state.

The release pin is separate from other inputs and choices:

- The appearance identity is pinned by its own SHA-256 in `design/identity.json`.
- Utility entries and the machines allowed to receive them are selected by
  private chezmoi independently from bundle publication.
- Shell plugin revisions live in `components/shell/pins.json`; explicit
  dependency staging is separate from sourcing Zsh.
- Host profiles and native settings remain consumer decisions. Publishing a
  module does not select it on a machine.
- The 0.5.0 Away companion remains a separate opt-in helper/unit selection; it
  is not included by selecting the 0.4.3 core. A future single-bundle selection
  requires a separately qualified next whole bundle and consumer review.

## Earlier qualification

The [0.3.1 shell and appearance receipt](planning/components-0.3.1-receipt.md)
retains the quiet-read correction, installed prompt and cache checks, and
earlier appearance qualification. Its [machine-readable record](../data/history/components-0.3.1.json)
is frozen. Those dated results do not establish current physical-device or
human visual acceptance.

## Maintenance path

1. Edit the canonical owner under `components/`, keeping personal policy and
   independent project behavior with their current owners.
2. Regenerate public component examples with
   `python3 scripts/export-components.py --write`, then run
   `python3 scripts/export-components.py --check`, the module tests and focused
   headless checks.
3. Build the explicitly listed inputs with
   `python3 scripts/build-components.py --output NEW_DIR --source-commit FULL_COMMIT`.
   Review the deterministic archive and root manifest before publishing a new
   immutable version.
4. Update the exact consumer code pin and prepare verified derived files. Review
   the scoped status, diff and dry run before applying only selected targets.
5. Record per-host convergence, repeat behavior and preserved native state
   separately from isolated rendering or physical acceptance.

Public builds and checks use repository source and declared inputs. They do not
need the private chezmoi checkout. There is no broad distribution installer;
portable guides and explicit, reviewable consumer steps remain the adoption
path.
