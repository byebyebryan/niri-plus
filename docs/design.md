# Neutral Slate

Neutral Slate pairs warm-charcoal UI surfaces with a pure-black workspace and
Balanced+ terminal. Clear Blue marks focus and selection; status colors and
normal/bright terminal pairs stay distinct. Noto Sans UI and Meslo terminal
typography remain.

This identity is installed on Carbon, Starship and Snap through components
0.4.3. The [deployment record](reference.md#working-setup) distinguishes
installed checks from physical display and normal-use acceptance. The gallery
below uses sample content.

The [contrast study](design/contrast.md) retains the preceding desktop baseline
and terminal comparisons. Balanced+ and the crisper desktop are selected; the
other terminal options remain references.

## Capturing the desktop

Current showcase videos and stills use **1280×800 at compositor scale 1**;
Chrome uses **125% browser zoom**. The smaller native desktop makes interface
text readable while keeping both working halves and the surrounding desktop
in view. Images preserve their complete frame and native aspect ratio. Use the
full-size image or video controls for closer reading.
Earlier capture and qualification records retain their original dimensions.

## Direct device controls

The [interactive controls illustration](../design/rofi-controls/index.html)
shows Network, Audio and Bluetooth in the shared Plus frame: green current
device framing, independent blue keyboard selection, explicit state labels,
and an action strip separated from status. The illustration uses fictional,
stateful sample devices. The [controls recipe](recipes/rofi-controls.md)
explains the native focused-device workflow and its current acceptance boundary.

## Desktop overview

The browser and terminal share the screen over an opaque black background,
with the focused window marked by a clear border. There is no permanent bar.
This HTML/CSS composition uses sample content.

<!-- bryan-linux:overview -->
The overview shows browser work beside a terminal, with focus on the terminal.
It is an illustration; no desktop action is performed.
<!-- /bryan-linux:overview -->

The frame below shows the current desktop running in the staged Arch reference:
Chrome on the former Niri Plus homepage beside Kitty/Zsh, with a black workspace and
the selected native theme. The terminal uses a clean public sample project.
[Watch the desktop overview](tour.md#native-reference-demo)
or explore the earlier [browser/files](tour.md#browser-and-files),
[terminal](tour.md#terminals-and-agents), and
[information/clipboard](tour.md#information-when-i-want-it) recordings.

[![Staged Arch desktop with the former Niri Plus homepage in Chrome beside Kitty over a pure-black workspace.](../assets/arch-reference/desktop-sidebar-800.png)](../assets/arch-reference/desktop-sidebar-800.png)

*Native 1280×800 staged Arch guest · components 0.4.3 · Chrome 125% browser zoom · compositor scale 1.
[Open full-size capture](../assets/arch-reference/desktop-sidebar-800.png) ·
[Capture details and review status](planning/swaync-reference-sync-20261107.md).*

## Surface gallery

Inspect Launch, Information, Terminal, and Login/lock. The examples show a
selected row, named picker actions, panel hardware states, a terminal selection,
and transient feedback. All values are fictional, and controls change these
illustrations only. Readable content remains available without JavaScript.

<!-- bryan-linux:gallery -->
The gallery shows a launcher, an information panel, a terminal, and neutral
login/lock surfaces. All content is an illustration with fictional values.
<!-- /bryan-linux:gallery -->

## Palette

The workspace background uses `#000000`. The overview places those black
workspaces against a charcoal `#111213` surround, keeping empty workspace
boundaries visible. UI canvas, panels and raised controls retain their own
warm-charcoal roles. Login and lock surfaces retain their neutral secure palette.

The desktop palette names each color's job. The terminal has independent
background, foreground, cursor, selection, and sixteen ANSI values. Its error,
success, warning, and blue families relate to the desktop without sharing exact
values. Normal and bright entries have deliberate shade separation.

<!-- bryan-linux:palette -->
The swatches list the selected Neutral Slate roles. The terminal uses a complete
sixteen-color ANSI table.
<!-- /bryan-linux:palette -->

## Typography and details

Noto Sans is used for UI text; MesloLGS Nerd Font keeps terminal characters and
symbols together. Source Han Sans CN is the CJK fallback. The specimen shows
Latin, Chinese, terminal glyphs, selected text, and the shared spacing and focus
details. It illustrates the selected design; native toolkit rendering can vary.

<!-- bryan-linux:typography -->
Noto Sans is the UI face; MesloLGS Nerd Font is the terminal face. Source Han
Sans CN is the CJK fallback.
<!-- /bryan-linux:typography -->

## Use the theme

The selected [identity profile source](https://github.com/byebyebryan/bryan-linux/blob/main/design/identity.json)
generates the public [identity export](../data/identity.json), the site's
[appearance CSS](../assets/identity.css), palette specimen, and the
[Neutral Slate Kitty fragment](../examples/kitty/neutral-slate.conf). The
[appearance recipe](recipes/appearance.md) links to frozen Niri, Rofi, SwayNC,
Gtklock, Qt, and KDE examples. They contain appearance settings only; Kitty
input, paste, glyph, session behavior, and other component actions retain their
existing owners.

Start with the [setup guide](setup.md), then use the
[Kitty and Zsh guide](recipes/terminal.md) for terminal colors and typography.
The [architecture guide](architecture.md) and
[desktop reference](reference.md) describe component ownership and everyday
entry points. The gallery is a design specimen and does not claim to be a
recording of the deployed desktop.
