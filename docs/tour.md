# A day between two halves

My desktop follows what I'm doing: interacting with the web, building in a
terminal, or returning to work somewhere else. These are the small routines
that shaped it.

The recordings show the desktop before I renamed it from Niri Plus to
Bryan’s Linux. Each clip identifies the version and any sample devices.

## Device controls

When I need the screen to stay on, I open Apps with `Mod+D`, choose **System**
and type `keep screen on`. Power lets me pick a duration and return to work.
If I already know which picker I need, I can open it directly.

The recording shows all six 0.13.1 controls with sample devices. Choose a
chapter to jump to the setting you need.

<!-- bryan-linux:demo-daily-controls-800 -->
[Watch the silent 0.13.1 recording](../assets/demo-daily-controls-800.mp4).
Open Apps (0:11), search System (0:14), set a temporary display hold in
Power (0:20), review an audio change (0:34), compare Wi-Fi adapters (0:49),
keep a Bluetooth pairing (0:57) and adjust brightness (1:11).
<!-- /bryan-linux:demo-daily-controls-800 -->

[Set up the six controls](recipes/rofi-controls.md#install-with-an-agent)
or [see the Arch reference recording](#native-reference-demo).

## Explore the workflow

<!-- bryan-linux:workbench -->
[Browse the guide](../assets/workflow-browser-daily-800.png),
[check the project in Kitty](../assets/workflow-terminal-daily-800.png)
and [open System with sample devices](../assets/workflow-controls-daily-800.png).
The [SwayNC panel](../assets/workflow-panel-sidebar-800.png) comes from the
separate Arch reference recording.
<!-- /bryan-linux:workbench -->

## Browser and files

Chrome handles browsing, reading, transactions, and web applications for both
work and personal life. Dolphin and graphical file pickers belong here too:
opening a download or choosing a file to send should feel ordinary.

Niri gives the browser room, then lets me return to a terminal without navigating
a stack of overlapping windows. My preference for terminal operations still
leaves plenty of useful work for the mouse.

**Try the pieces:** start with [the base desktop](setup-agent.md#3-install-the-first-session-packages)
and its portal and file-dialog checks.

The [earlier browser/files recording](tour-earlier.md#browser-and-files) shows
the full download, default-application and native file-chooser sequence.

## Terminals and agents

Kitty is the terminal. Native coding agents stay responsible for their own
conversations and authentication. Agent Plus provides an entry point into
dedicated TUI windows: open one, return to one, or request another window.

<!-- bryan-linux:agent-desktop -->
[View the dated 2026-10-31 Agent Plus sample capture](../assets/agent-plus-site-800.png),
rendered by Rofi with the installed desktop theme. Hosts, environments and window
titles are documentation samples; no live agent sessions are shown.
<!-- /bryan-linux:agent-desktop -->

I like commands and configuration that I can inspect, repeat, and ask an agent
to work with. That same preference connects coding, troubleshooting, and system
management.

**Try the pieces:** [Agent Plus](https://dev.byebyebryan.com/fleet-plus/projects/agent-plus/)
and the [launcher reference](reference.md#launchers).

The [earlier terminal recording](tour-earlier.md#terminal-and-browser) shows
the original guest sample check and column navigation.

## Information when I want it

There is no permanent bar. `Mod+N` opens SwayNC for notifications and system
information. The custom panel brings time/date, CPU, RAM, active NVIDIA GPU information, primary network activity,
connected Bluetooth devices, and battery information into one divided surface.

<!-- bryan-linux:panel-desktop -->
[View the full 1280×800 desktop capture](../assets/workflow-panel-sidebar-800.png), showing
SwayNC beside the Niri Plus homepage and Kitty in the staged Arch reference.
CPU, RAM and Ethernet readings come from the guest.
<!-- /bryan-linux:panel-desktop -->

The details matter: metrics refresh while the panel is open, missing hardware
sections hide, and battery estimates follow the reported charge limit. Volume and
brightness keys show brief replaceable feedback. Clipboard history is a separate
Rofi picker on `Mod+Y`, with text and images kept in their original form.

The [earlier information/clipboard recording](tour-earlier.md#information-and-clipboard)
shows the full text/image restore, Delete, Cancel and confirmed Clear sequence.

To change a setting, I open [System](#device-controls) from `Mod+D`.
The [controls guide](recipes/rofi-controls.md#daily-controls) covers the
pickers and their actions.

**Try the pieces:** [notifications](recipes/notifications.md) and
[clipboard history](recipes/clipboard.md).

## Work that can move between machines

A laptop is an entry point to work on other hosts. `Mod+S` opens SSH Plus and
`Mod+G` opens Tmux Plus. Their filters and named actions keep access close to
the keyboard. Agent Plus uses `Mod+A` to reach native agent windows.

Remote access is configured explicitly. Installing a picker does not grant
access to another computer or require the entire observation stack.

**Try the pieces:** [Fleet Plus](https://dev.byebyebryan.com/fleet-plus/start/)
explains the independently useful projects and their prerequisites.

## Native reference demo

This November recording shows components 0.4.3 and SwayNC 0.12.6-17.
The sidebar shows actual guest readings and sample notifications. The
[Arch setup](planning/swaync-reference-release2-20261114.md) has since
moved to SwayNC 0.12.6-20.

The final Audio scene has an outdated notice. Changing the default can
redirect active audio, including calls. The [newer controls](#device-controls)
let you review that change first.

<!-- bryan-linux:demo-desktop-sidebar-800 -->
[Watch the Arch reference](../assets/demo-desktop-sidebar-800.mp4).
Inspect the sample project, open the sidebar, restore Do Not Disturb, then
inspect the guest’s virtual audio devices.
<!-- /bryan-linux:demo-desktop-sidebar-800 -->

The [earlier recordings](tour-earlier.md) include the original Audio and
Network walkthrough and retain their source pins and media bytes.

## About the demonstrations

The workflow explorer links each unedited 1280×800 frame to its own recording.
Chrome uses 125% zoom and Niri uses scale 1. The
[daily controls recording](planning/daily-controls-capture-20261230.md)
shows public sample content and simulated device state. The
[Arch reference recording](planning/swaync-reference-sync-20261107.md)
shows the staged guest.

The identity gallery remains illustrative. The Agent Plus image is a real Rofi
rendering of its production presentation frame with sample entries and the
installed desktop theme; it does not exercise agent sessions or remote hosts.
Whole-monitor browser sharing is not shown in any clip. The earlier full
reference replays used the conditional
[WLR compatibility package](../tools/vm/desktop/wlr-compat/README.md).
Read the [superseded Git documentation capture receipt](planning/capture-refresh-git-800-receipt.md),
the [previous 800p capture receipt](planning/desktop-800-receipt.md),
the [previous showcase receipt](planning/resource-and-showcase-receipt.md),
the [reference and controls receipt](planning/black-workspace-receipt.md)
or the [earlier demonstration receipt](planning/desktop-demonstration-receipt.md).
The [media record](../assets/provenance.json) lists versions, measurements,
source and output hashes, fixture labels, processing and separate review status.

Human playback and aesthetic review remain pending and separate from the
automated browser checks.
