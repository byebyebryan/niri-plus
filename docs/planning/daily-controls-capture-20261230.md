# Daily controls recording, 30 December 2026

[Watch the recording](../../assets/demo-daily-controls-800.mp4) or
[open the chapter links](https://dev.byebyebryan.com/niri-plus/tour/#device-controls).

This is a continuous recording of real Wayland clients in a private Niri
session. The device lists, readings and effects come from the sample backend
in [components 0.13.1](https://github.com/byebyebryan/niri-plus/releases/tag/components-v0.13.1).
The earlier staged Arch guest remains on 0.4.3. Its separate
[sidebar recording](swaync-reference-sync-20261107.md) supplies Check in
the workflow explorer.

## What the recording shows

| Start | Scene | Observed result |
| --- | --- | --- |
| 0:00 | Desktop | Chrome shows the controls guide. Kitty shows the public checkout and an export check with no changed files. |
| 0:11 | Apps | The private Rofi application list contains the six published picker entries. |
| 0:14 | System | Typing `keep screen on` selects Power. |
| 0:20 | Power | A 30-minute hold becomes active, then the normal idle policy returns. |
| 0:34 | Audio | The picker warns that a call could follow the new default. Cancel leaves the output unchanged. |
| 0:49 | Wi-Fi | Two Studio results use different adapters. Details identifies the saved profile on wlan0. |
| 0:57 | Bluetooth | Cancel leaves the speaker paired after reviewing Forget device. |
| 1:11 | Display | Tab selects Brightness +5%. Two presses of Enter raise the sample reading from 45% to 55%. |

The workflow explorer links Browse to 0:00, Build to 0:08 and Controls to
0:14 in this take. Check links to 0:11 in the November recording. Its readings
belong to that guest.

## Capture conditions

- The component archive and manifest matched the published hashes. All 64
  payloads matched their recorded bytes and modes. The six launchers ran
  from that extracted bundle with `--fixture`, the generated Neutral Slate
  theme and a private callback trace.
- Chrome opened a loopback copy of the served guide at
  [89586c4](https://github.com/byebyebryan/niri-plus/commit/89586c45cd4d50ef20938e7b72e173826b76ca78)
  at 125% zoom. A separate clean checkout at that commit supplied the Git
  and export commands in Kitty. The prompt uses a minimal Zsh configuration.
- Niri ran at scale 1 on an isolated 1280×800 Xvfb display. The clients used
  the private Wayland socket, separate home and runtime directories, and
  unavailable system and session buses. Scripted keys went to that display.
  Rofi read the six desktop files. Private command wrappers reported the
  chosen entry so the capture driver could start its matching sample picker.
- FFmpeg captured the full output with no pointer, audio, cuts, overlays,
  resizing or speed changes. The original fast-start H.264 file has 2,417
  frames at 30 fps, runs for 80.567 seconds and occupies 4,870,457 bytes.
  The poster and three workflow images are independent full-output grim PNGs.
- Full decode succeeded. Black-frame detection found no intervals of 0.20
  seconds or more. Each of 28 sampled video frames scored above 0.99 in a
  full-frame SSIM comparison with the matching native still. Callback traces
  confirmed the hold, restoration, both cancellations and brightness steps.

The [media inventory](../../assets/provenance.json) records hashes, exact
software versions, timestamps and source pins. The previous recordings and
asset records are preserved. Human playback review and physical device
acceptance remain separate. No live radios, calls, display settings, idle
services or personal desktop sessions were used.
