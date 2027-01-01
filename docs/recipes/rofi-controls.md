# Direct Rofi controls

Open a control from `Mod+D`, search for the device or task you want, then
choose an action. SwayNC, Session and Clipboard keep their existing shortcuts.

The installation commands here use the published Niri Plus filenames through
0.13.1. If you are evaluating code from the current branch, read the
[0.14 migration notes](../releases.md#moving-from-niri-plus) before copying files.

[Components 0.13.1](https://github.com/byebyebryan/bryan-linux/releases/tag/components-v0.13.1)
include [Power, Display and System](#daily-controls), per-stream Audio controls
and the [Wi-Fi and Bluetooth action menus](#wi-fi-and-bluetooth-actions).
This patch adds a review step before changing an audio default and restores
manual display positions on profile rollback. You can
[install the controls separately](#install-with-an-agent). The
[Arch reference](../setup-agent.md) keeps the 0.4.3 action strip shown below.

## Native controls in use

From **Apps**, open **System** and type `keep screen on`. Choose **Power**,
open **Keep screen on**, then choose how long you need. Use the arrows and
Enter to select a visible action. Tab and Shift+Tab cycle the quick actions
for the same item.

Choose a chapter to watch a task in the 0.13.1 menus. The devices and changes
are simulated.

<!-- bryan-linux:demo-daily-controls-800 -->
[Watch the silent controls demo](../../assets/demo-daily-controls-800.mp4).
Open Apps at 0:11, System at 0:14, Power at 0:20, Audio at 0:34, Wi-Fi at 0:49,
Bluetooth at 0:57 and Display at 1:11.
<!-- /bryan-linux:demo-daily-controls-800 -->

[Continue to the 0.13.1 controls](#daily-controls) or
[watch the 0.4.3 Arch guest](../tour-earlier.md#audio-and-network-in-the-november-arch-guest).

## Arch reference inputs

The [0.4.3 release](https://github.com/byebyebryan/bryan-linux/releases/tag/components-v0.4.3)
pins the complete 44-file bundle, API 1:

| Input | Exact value |
| --- | --- |
| Component code commit | `07cf4a393314c195ace7e66d162f21d3a2f73136` |
| [Component archive](https://github.com/byebyebryan/bryan-linux/releases/download/components-v0.4.3/niri-plus-components-0.4.3.tar.gz) SHA-256 | `146b4d4b81dac3804b5836348045b5b89a8fa3c62719b643a90302da8346d87a` |
| Root `manifest.json` SHA-256 | `31a30ac9f11dcb4182e9b0c26e5c33ca741bdb28a2c1a195f298db8ea79dd79b` |
| Identity and public source snapshot | `07cf4a393314c195ace7e66d162f21d3a2f73136` |
| Independent `design/identity.json` SHA-256 | `c4d61361a61dcd900e23c07d01f02ebe6b326529ccd144e86c7460d672ea1e5e` |

[Try the 0.4.3 action strip illustration](../../design/rofi-controls/index.html).
It uses fictional devices and simulated outcomes. The green frame marks a
connected/default device; blue marks keyboard selection. Muted, Saved and
Paired remain readable text states.

## Everyday use

In the **0.4.3 Arch reference**, open `Mod+D` and choose **Network**, **Audio**
or **Bluetooth**. Up/Down moves through devices. The landing list has fixed
**Open / Details** actions.
Tab and Shift+Tab cycle them. Open pins the chosen device into a focused page.
The 0.4.3 reference shows its operations in a strip. Enter runs the selected
action. Left/Right and Ctrl+B/Ctrl+F edit search. Escape/Ctrl+G closes the menu.
Back restores the list's filter and selection. Alt+R refreshes native facts
and requests a bounded scan for the selected Wi-Fi adapter when available.
The focused adapter also exposes an explicit Rescan action. Editable lists
never receive a periodic refresh timer.

| Utility | Routine actions | Native tools retained |
| --- | --- | --- |
| Network | Saved profiles and nearby personal/open Wi-Fi, credentials, connect/disconnect, per-adapter scan, global Wi-Fi radio | `nm-connection-editor`; `nmtui` recovery |
| Audio | Separate output/input defaults, repeatable 5% volume steps, mute | `pavucontrol` for streams, ports and profiles |
| Bluetooth | Paired connect/disconnect, adapter power, bounded discovery, explicit pairing and trust | `kitty -- bluetoothctl` recovery |

The **Advanced settings** row appears when its native tool is available.
Opening it closes this menu and hands off to that tool. Opening a menu never
starts a missing service, unblocks a radio, changes a connection or starts
Bluetooth discovery. NetworkManager, BlueZ and the existing audio server keep
device ownership; the helpers add no startup service.

### Wi-Fi and Bluetooth actions

[Components 0.12.0](https://github.com/byebyebryan/bryan-linux/releases/tag/components-v0.12.0)
introduced these menus. Install the complete controls package, the
`desktop-controls` helper and the launchers from one release together.
File-by-file installers must include `action_menu.py` and `inventory.py`
with the rest of `niri_plus_controls`.

- Open a Network or Bluetooth item to see its actions. Use **Up/Down** and
  **Enter** to choose a row. **Tab** and **Shift+Tab** move the same
  highlight through common actions, skipping disabled rows, trust changes
  and Forget.
  Progress screens use the same controls. In 0.12.0 Audio keeps its action strip.
- Search filters the list. On a pinned item, all facts and choices stay
  visible or reachable by scrolling. **Back** restores the filtered list.
  In Details, use **Up/Down** to scroll, **Alt+R** to reread the values and
  **Enter** to go back.
- Network puts active links first. A compatible nearby Wi-Fi network and its
  saved profile share a row when the match is clear. The current link shows
  signal from its associated access point when known. Profiles with the same
  name keep separate rows and show their UUIDs.
- **Saved networks** includes profiles that are currently unavailable.
  Searching for an older network can lead straight to this group.
  Open it to keep filtering, or choose **Back** to return to Network.
  With Wi-Fi off, look for **Wi-Fi radio** first. A hardware block needs
  to be cleared on the device.
- **Switch network** names the Wi-Fi connection that would be replaced on
  the selected adapter. Cancel is selected first. If that link changes
  before submission, review the new choice. IP addresses belong to the
  active connection or adapter. The connectivity check covers the system.
- **Alt+R** on a Wi-Fi entry keeps search editable. Press it again to check
  an outstanding scan on that adapter. **Rescan this adapter** opens a
  progress view and returns to the list after a fresh scan. **Cancel
  connection** appears only while the exact request is activating. If the
  connection finishes first, it stays up. Choose **Disconnect** to end it.
- Turning off Wi-Fi or a Bluetooth adapter asks you to review the affected
  connections. If a connection changes, review the action again, even if
  the new device or network has the same name.
- Bluetooth shows connected devices first. Devices with the same name
  show their addresses. When Bluetooth is off, open an adapter to reach
  its power controls.
- To reconnect a trusted, paired device with a unique name, select it and
  press **Enter** to open it. If **Connect** is highlighted, press **Enter**
  again. A change in the device or its connection cancels that shortcut.
  Other devices open on **Details**. After a connection attempt the menu
  returns to **Details**, so another Enter only shows information.
- Choose **Find devices** for a powered adapter to start discovery directly
  from the list. **Details** on that row shows the adapter without scanning.
  Press **Enter** on **Show results now** or wait up to 20 seconds.
  Discovered devices appear first. A **Last seen** entry has disappeared
  and cannot be paired. Search again to check for it. Interactive pairing
  allows up to two minutes, subject to the device's own timeout.

#### Forget a network or device

Use **Disconnect** to end a connection and keep it for later. To remove
it, open the item and use **Up/Down** to select **Forget network** or
**Forget device**. **Cancel** is selected first. Check the identity on
the second row before choosing it.

- **Network** removes one saved profile by UUID across all adapters.
  Open **Saved networks** for an out-of-range profile or when Wi-Fi is off.
  The profile must be disconnected on every adapter, with no connection
  request in progress. Forget is available for persistent, editable,
  current-user-only profiles on open and personal Wi-Fi networks when
  NetworkManager can verify the profile version and permissions. Use
  **Advanced settings** for shared or managed profiles. Reconnecting may
  require the password. Removal does not verify erasure from a separate
  password wallet.
- **Bluetooth** removes one pairing on the adapter shown beside the device
  address. Turn the adapter on and disconnect the device first. A nearby
  or last-seen device without a current pairing has nothing to forget.
  Pair the device again to reconnect.

**Back** and **Cancel** keep your search. If the item changes during
confirmation, review it again. The picker checks the native result and
rereads the inventory before reporting success. It then clears the search
so the remaining entries are visible. If removal cannot be verified,
refresh the list before trying again.

## Network details

Choose an exact saved profile when several match. Nearby APs are grouped by
raw SSID, security and adapter; activation reselects a compatible AP instead of
permanently binding to a BSSID. Ethernet uses existing saved profiles. New EAP,
hidden, WEP, hotspot, VPN and secondary-profile editing stay in the native editor.
Unavailable saved profiles cannot be activated speculatively.

For new personal Wi-Fi, choose **Connect and remember** or **Connect once**,
then enter the password in a separate masked native prompt. Remember creates
a current-user NM-owned profile with autoconnect. Once creates a volatile
profile without autoconnect. Existing profiles retain their permissions,
storage flags and autoconnect choices. Agent-owned secrets use the compatible
Secret Service schema; an unavailable or incompatible wallet is an explicit
failure, not a promise that KWallet and NM secret agents are interchangeable.
Incorrect credentials require an explicit retry.
Open networks first show a Cancel-first warning naming the network and adapter;
continuing rechecks security and identity. New open profiles need no password.

Pending names the native request. **Close menu** leaves an accepted activation
running; only a bounded, noninteractive monitor may remain. **Cancel connection**
revalidates and cancels that exact owned activation. It cannot promise to
restore a previous network. Disconnect and global Wi-Fi-off confirmations name
their impact; global Wi-Fi affects every managed Wi-Fi adapter, preserving Ethernet.
Connected describes observed NM state, with connectivity reported separately.

## Audio and Bluetooth details

Audio's **Adjust** page keeps its device and selected action after a verified
change. Volume preserves channel balance and never implicitly unmutes an input.
Up stops at 100%. An already amplified device steps down gradually.
The server can redirect active streams when the default changes, even on
older releases. See [Audio](#audio) for the current review step.

Bluetooth discovery is explicit and bounded to 20 seconds. Only this client's
scan is released on close. Pairing is a separate choice for a discovered device,
with its address in Details, PIN/passkey input or a matching-code confirmation,
and keyboard code/progress when required. Pairing never silently enables trust.
**Trust device** is a separate confirmed operation. To remove a pairing in
0.12.0 or later, see [Forget a network or device](#forget-a-network-or-device).
**Cancel pairing** targets an owned outstanding Pair request; a connection wait
uses **Stop waiting**, since it has no NM-style activation handle. Stopping a
connection wait never rolls back an externally completed connection.

Passwords, PINs and authentication codes stay out of continuation metadata,
arguments, environment variables, history, logs and clipboard. Visible pairing
codes are held in controller memory and rendered only where needed. Masking is
visual privacy, not a promise of isolated or erased process memory.

## Daily controls

With **components 0.13.1**, you can open each picker directly.
If you prefer one place to start, open **System** and
search by task. Try `wifi`, `headphones`, `microphone`, `brightness`, `battery`,
`keep screen on`, `power saver`, `dnd` or `lock`. Search for `suspend` to
find Session or `prevent idle suspend` to find Power. Press **Enter** to
open the selected picker, the SwayNC panel or the existing Session menu.
Opening Session runs no action. **Esc** closes the picker you opened.

System shows brief status where available. A slow service can leave its
hint blank. **Alt+R** updates the snapshot. Task search ignores changing hints
such as the current Wi-Fi name. System never initiates a radio scan, reads
notification text or queries monitor brightness. It runs only while open.

Within a picker, open an item to see its actions. **Up/Down** and **Enter**
work on the visible rows. **Tab** and **Shift+Tab** move the same selection
through common actions. Use the arrows for **Forget** and indefinite holds.
After **Tab**, press **Enter** to choose the highlighted row. Confirmations
still appear where required.

### Power

- Open **Battery** for charge, remaining time and health when UPower reports
  them. **Power profile** lists the choices advertised by power-profiles-daemon.
  An application holding a profile can make switching unavailable.
- **Prevent idle suspend** lets the display sleep. **Keep screen on** pauses
  both the display and suspend timers. Choose 15 or 30 minutes, 1 or 2 hours,
  or **Until cancelled**. An indefinite hold or a change between modes asks
  for confirmation with **Cancel** selected.
- To finish early, open the active mode and choose **Resume normal idle policy**.
  Closing Rofi leaves the hold in effect. Expiry, lid close, sleep or ending
  the idle service clears it. The helper re-arms the timers for the current
  power source and lid state. **Idle policy** shows which timers are paused.

This feature works through the matching [idle helper](session.md#install-idle-and-battery-wiring).
It leaves automatic locking, manual sleep and critical battery alerts in place.
Other power managers and hardware policies still apply. If the helper or a
required lid sensor is unavailable, the menu explains the missing capability.

### Display

Open **Panel brightness** and choose a 5% step. Repeat **Enter** to keep
adjusting that panel. With a uniquely mapped, connected DDC/CI monitor,
open its connector and choose **Read brightness** or a step. These requests
use only that monitor's bus. A missing or unsupported backlight leaves the
other display controls available.

Open an active output to try a scale or an advertised mode. **Profiles**
uses the existing [Kanshi configuration](displays.md#adapt-the-profiles).
Kanshi decides whether the named profile fits the attached displays. The
picker recognizes simple named profiles in the default file with no
`include` or `exec` directives. It skips mode changes for custom modes.

**Revert** is selected first. To accept a preview, choose **Keep change**
within 15 seconds. The guard also tries to restore the layout if you press
**Esc**, close the menu or lose the picker process. For profile previews,
it reapplies the previous profile and restores manual mode, transform,
scale and position settings. The picker skips a preview if it cannot
identify the settings needed for rollback.

Before restoring, the guard checks the compositor, outputs and applied
state. A hotplug, external layout change or lost connection can prevent
restoration. Check the current
outputs and use the [display recovery steps](displays.md#start-one-owner)
if needed. A kept change applies to this session. A later profile change
can replace it. Neither Niri nor Kanshi configuration is rewritten.

### Audio

Search by the start of a word, for example `mic` for microphone or `muted`
for muted devices. Open a result to see **Details** selected first. Press
**Down** or **Tab** once to reach **Adjust** when available. Repeated
**Enter** adjusts the same device or application. If Audio cannot verify
a change, it moves the selection to **Back** or **Details**. Refresh before
trying again.

- Choose **Move to** on a playing application to route just that stream.
  Use the stream number and current output to distinguish two streams from
  the same application.
- Choose **Set default** on a device to change the preferred input or output.
  Active calls, playback or recordings may follow the new default, depending
  on server policy. Check the named device and direction before confirming.
  **Cancel** is selected first. The picker sends a single default request.

Open a **Headset profile** row to review available Bluetooth playback or
call profiles. A switch can interrupt sound or microphone use, so **Cancel**
is selected first. Continue to use `pavucontrol` for ports and other mixer
settings. Playback titles and file paths are omitted from application rows.

## Install with an agent

Give your agent this recipe and let it inspect the existing configuration
authority first. Choose one version for all controls files.

- For the **0.4.3 Arch reference**, use the source and hashes at the top of
  this page.
- For the **0.12.0 action menus**, use commit
  [`bfced911beaa359f02cf3e0b81621a0115cbed69`](https://github.com/byebyebryan/bryan-linux/tree/bfced911beaa359f02cf3e0b81621a0115cbed69)
  or the [0.12.0 archive](https://github.com/byebyebryan/bryan-linux/releases/download/components-v0.12.0/niri-plus-components-0.12.0.tar.gz).
  Verify the archive and manifest against the 0.12.0 entry in the
  [release catalog](../../data/component-releases.json). The identity digest
  above also applies to this version.
- For **0.13.1 daily controls**, use commit
  [`611974496e9a974c19fcbcf168f0bdd3f85a63a7`](https://github.com/byebyebryan/bryan-linux/tree/611974496e9a974c19fcbcf168f0bdd3f85a63a7)
  or the [0.13.1 archive](https://github.com/byebyebryan/bryan-linux/releases/download/components-v0.13.1/niri-plus-components-0.13.1.tar.gz).
  Verify both digests against the [release catalog](../../data/component-releases.json).
  This version retains the same identity digest. The catalog also keeps the
  [0.13.0 release](https://github.com/byebyebryan/bryan-linux/releases/tag/components-v0.13.0) for recovery.

Record the source commit and bundle hash.
Inspect existing files and keep preimages before merging; on a managed machine,
change its configuration authority rather than copying over deployed files.
No privileged service/network handover is part of this installation.

Set `NIRI_PLUS_CHECKOUT` to a separate checkout at the selected commit.
Leave existing checkouts on their current branches. Verify the commit and identity
digest before using the paths below. Alternatively, verify the release archive's
SHA-256 before extracting it, check the root manifest hash and every payload
hash/mode, and set `NIRI_PLUS_CHECKOUT` to the extracted root. Supply the
independently verified identity at `$NIRI_PLUS_CHECKOUT/design/identity.json`.

On Arch, the additional runtime interfaces are `python-gobject`, NetworkManager's
libnm introspection, `libsecret`, `rofi`, `libpulse` (`pactl`) and `bluez`.
Keep the already chosen NetworkManager, PipeWire/PulseAudio, BlueZ, wallet and
polkit providers. Keep the advanced tools above available for recovery.

Install the complete `components/desktop/lib/niri_plus_controls/` directory to
`~/.local/lib/niri_plus_controls/`, and these four executable entrypoints from
`components/desktop/bin/` to `~/.local/bin/`:

```text
desktop-controls
desktop-network-menu
desktop-audio-menu
desktop-bluetooth-menu
```

For 0.13.1, include all 21 Python modules. Add `desktop-power-menu`,
`desktop-display-menu` and `desktop-system-menu` with their matching desktop
entries. Install the matching `desktop-power` helper for temporary holds.
Keep the existing `desktop-session-menu` and `swaync-client` for their
System entries. The additional controls use the following local services.

| Capability | What to select |
| --- | --- |
| Power readouts and profiles | PyGObject with GIO, UPower and power-profiles-daemon where available |
| Temporary idle overrides | Matching `desktop-power`, Power launcher and library, existing `desktop-idle.service`, session and system buses, logind-enabled swayidle and a readable lid state on laptops |
| Panel and external brightness | `brightnessctl` for backlights, optional `ddcutil` with existing access to that monitor |
| Output previews | Niri IPC and an active session, plus an existing Kanshi instance and `kanshictl` for named profiles |

For Chinese network or device names, install a font that covers those
characters. The Arch guide uses `adobe-source-han-sans-cn-fonts`. If a name
appears as boxes, check font coverage before changing a saved connection.
The isolated Wayland check uses `pango-view` to verify the Chinese sample
alongside the layout and keyboard checks.

The running idle helper must load the new version before it can offer holds.
If you already use it, select the matching helper through the same configuration
owner and restart only `desktop-idle.service` when ready. Keep the existing
power policy. Do not add a second idle manager.

Keep the package and its sibling entrypoints from the **same bundle**. They use
Python's standard library plus the native bindings; there is no pip installer.
`~/.local/bin` must be in the graphical session's PATH. Render the independently
pinned schema-2 identity through the same release's appearance module, then install
its two new outputs:

| Rendered output | Target |
| --- | --- |
| `niri-plus-controls.rasi` | `${XDG_CONFIG_HOME:-~/.config}/rofi/niri-plus-controls.rasi` |
| `controls-appearance.json` | `${XDG_CONFIG_HOME:-~/.config}/niri-plus/controls-appearance.json` |

The existing Rofi theme, terminal palette, Kitty behavior and Session/Clipboard
configuration retain their owners. Install the release's desktop
entries only after the complete package and appearance files are staged.
The downloadable [example inventory](../../examples/manifest.json) records each
generated file's producer. The wrappers alone are not standalone downloads.

For a fresh target with the reviewed source in `NIRI_PLUS_CHECKOUT`, the scoped
copies are below. On an existing managed target, use its native configuration
authority to produce these paths instead. The renderer prints the new staging
directory. Retain its generated manifest with the execution record.

```sh
(
set -eu
NIRI_PLUS_DESKTOP="$NIRI_PLUS_CHECKOUT/components/desktop"
NIRI_PLUS_CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/niri-plus"
mkdir -p "$NIRI_PLUS_CACHE"
NIRI_PLUS_STAGE=$(mktemp -d "$NIRI_PLUS_CACHE/controls.XXXXXXXX")
NIRI_PLUS_APPEARANCE="$NIRI_PLUS_STAGE/appearance"
python3 "$NIRI_PLUS_CHECKOUT/components/appearance/render.py" \
  --identity "$NIRI_PLUS_CHECKOUT/design/identity.json" \
  --output "$NIRI_PLUS_APPEARANCE"
install -d "$HOME/.local/lib/niri_plus_controls" "$HOME/.local/bin"
for source in "$NIRI_PLUS_DESKTOP"/lib/niri_plus_controls/*.py; do
  install -m644 "$source" "$HOME/.local/lib/niri_plus_controls/"
done
set -- network audio bluetooth
if [ -f "$NIRI_PLUS_DESKTOP/bin/desktop-system-menu" ]; then
  set -- "$@" power display system
  install -m755 "$NIRI_PLUS_DESKTOP/bin/desktop-power" "$HOME/.local/bin/"
fi
install -m755 "$NIRI_PLUS_DESKTOP/bin/desktop-controls" "$HOME/.local/bin/"
for utility in "$@"; do
  install -m755 "$NIRI_PLUS_DESKTOP/bin/desktop-$utility-menu" "$HOME/.local/bin/"
done
install -Dm644 "$NIRI_PLUS_APPEARANCE/niri-plus-controls.rasi" \
  "${XDG_CONFIG_HOME:-$HOME/.config}/rofi/niri-plus-controls.rasi"
install -Dm644 "$NIRI_PLUS_APPEARANCE/controls-appearance.json" \
  "${XDG_CONFIG_HOME:-$HOME/.config}/niri-plus/controls-appearance.json"
for utility in "$@"; do
  install -Dm644 "$NIRI_PLUS_DESKTOP/share/applications/niri-plus-$utility.desktop" \
    "$HOME/.local/share/applications/niri-plus-$utility.desktop"
done
)
```

For 0.13.1 this installs six pickers and the matching idle helper. It leaves
service activation to the [session setup](session.md#install-idle-and-battery-wiring).
For 0.4.3 and 0.12.0 it installs the three pickers those releases provide.

This renders all appearance outputs into staging but copies only the two
controls-specific files. It does not apply other toolkit files or restart
anything. Verify a fresh native menu and an actual task on the selected target;
merely finding the launcher entry does not qualify the backend.

## Verification and recovery

Use the owned checks in the reviewed checkout before selecting a personal host:
`scripts/check-rofi-controls-native`, `scripts/check-controls-wayland-native`, `scripts/check-controls-network-native`,
`scripts/check-controls-nm-agent-native`, `scripts/check-controls-audio-native`
and `scripts/check-controls-bluetooth-native`. Installed-bundle checks accept
their documented prefix/library overrides. The network service proof uses
private mount/network/UTS namespaces, not the host's NetworkManager.

For the new controls, `scripts/check-rofi-controls-native --only system`
uses an inert backend on a private X display. The Wayland check follows
the same keyboard from System into Display and repeats a brightness step
on a simulated panel. Run
`scripts/check-controls-session-native` for temporary output trials in a
nested Niri session with real Kanshi and swayidle, a private bus, simulated
power profiles, lid state and sleep signals. The private Audio check uses
virtual devices with active playback and recording clients. These checks leave physical
panel and DDC/CI brightness, docking, real suspend and headset switching
for separate device acceptance.

Physical Wi-Fi authentication/rfkill/removal, actual headset/microphone behavior,
and Bluetooth adapter/keyboard pairing still require separate acceptance on an
authorized device. An isolated protocol or virtual-device pass does not establish
those results. See the [implementation receipt](../planning/rofi-controls-implementation-receipt.md)
for the exact source and evidence. The Snap pilot additionally exercised the
frozen release in a private nested Wayland session at scale 1.25, then read
real Network/Audio/BlueZ inventories and device actions without executing them.
Connections, audio settings, pairings and protected services stayed unchanged.
That is startup/read-only acceptance, not a physical action or wallet-unlock pass.

To recover, close the menu, restore the reviewed desktop-entry/config preimages,
and use the retained native tools. Remove only the release files you installed
after checking for unrelated edits. Do not restart network/audio services, alter
pairings, stop another discovery client, or restart SDDM as cleanup.
