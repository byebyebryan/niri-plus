# Releases

Bryan’s Linux (老程的 Linux) is the project previously called Niri Plus.
It’s a desktop shell and a set of guides for an existing Arch Linux system.
Niri remains the compositor and has its own releases.

## Which version should I use?

| What you want | Start here |
| --- | --- |
| A complete setup to work through with an agent | [Arch reference guide](setup-agent.md) using the 0.4.3 core and the specified SwayNC package |
| The latest published daily controls | [Components 0.13.1](https://github.com/byebyebryan/bryan-linux/releases/tag/components-v0.13.1) and the [controls recipe](recipes/rofi-controls.md#install-with-an-agent) |
| To try the new names in isolation | [Development source](https://github.com/byebyebryan/bryan-linux) for **0.14.0**, still unreleased |

The website follows development. An example on the site may be newer than the
bundle you have installed. Use the archive for your version and check its
manifest before mixing in examples.

## Release calendar

I plan one release window each month, on the third Tuesday in Pacific time.
On the first Tuesday I decide what fits. On the second I freeze one commit
for a week of daily use. A change to the candidate starts a new test period.
If the candidate needs more work or nothing is ready, I skip that window.
Urgent fixes can ship as soon as they pass the relevant checks. Documentation
and the website can change at any time.

| Planned window | Choose scope | Freeze the candidate | Earliest release |
| --- | --- | --- | --- |
| January 2027 · 0.14.0 | January 5 | January 12 | January 19 |
| February 2027 | February 2 | February 9 | February 16 |
| March 2027 | March 2 | March 9 | March 16 |

Follow [GitHub Releases](https://github.com/byebyebryan/bryan-linux/releases)
or the [release feed](https://github.com/byebyebryan/bryan-linux/releases.atom).
Installing or updating is a separate decision. A release never upgrades your
desktop automatically.

## Moving from Niri Plus

A repository rename alone requires no change to your running desktop.
To update an existing SSH checkout, first check `git remote -v`, then run
`git remote set-url origin git@github.com:byebyebryan/bryan-linux.git`.
For HTTPS use `https://github.com/byebyebryan/bryan-linux.git`.

**0.14 is a breaking change.** Stage the new code in a separate directory.
Save the old bundle, file list, modes, settings and launcher entries first.
Close any open pickers and finish outstanding session actions before switching.

| Interface | Through 0.13.1 | From 0.14.0 |
| --- | --- | --- |
| Tag | `components-v0.13.1` | `v0.14.0` |
| Archive | `niri-plus-components-0.13.1.tar.gz` | `bryan-linux-components-0.14.0.tar.gz` |
| Python package under `~/.local/lib` | `niri_plus_controls` | `bryan_linux_controls` |
| Launchers under `~/.local/share/applications` | `niri-plus-*.desktop` | `bryan-linux-*.desktop` |
| Rofi theme under the config directory | `rofi/niri-plus-controls.rasi` | `rofi/bryan-linux-controls.rasi` |
| Control settings under the config directory | `niri-plus/controls-appearance.json` | `bryan-linux/controls-appearance.json` |
| Shell functions and variables | `niri_plus_shell_*` and `NIRI_PLUS_*` | `bryan_linux_shell_*` and `BRYAN_LINUX_*` |
| Session and suspend window IDs | `org.niri-plus.session` and `org.niri-plus.suspend` | `org.bryan-linux.session` and `org.bryan-linux.suspend` |

Switch the wrappers, library, launchers and appearance files together. Retire
only the old launcher entries you installed, including any pinned launcher IDs.
Keep one copy of each service and startup entry. The `desktop-…` command names,
Niri’s own settings and independently released projects keep their names.
Update custom shell hooks before opening a new shell. Keep the previous shell
open until you have checked the new one.

Check System and all five pickers, confirm there is one launcher per task and
verify that your saved settings still work. To roll back, remove only the new
files from your installation list and restore the old set together. Verify the
previous hashes and modes, then repeat the checks in a new session.

## What ships

The [component inventory](https://github.com/byebyebryan/bryan-linux/blob/main/components/metadata.json) supplies the version and
the explicit file list. A new release includes the archive, its exact
`manifest.json`, `dependencies.json` with runtime requirements and shell plugin
pins, and `SHA256SUMS`. The release notes identify the tested commit, install
and rollback steps, breaking changes and any untested hardware.

I build twice from that commit and compare every byte. I check the examples,
site, shell and desktop controls, then test a clean Arch setup, upgrade,
rollback and a second install with no changes. The tag must resolve to the
tested commit. I verify downloaded files before updating the
[release catalog](../data/component-releases.json). I keep VM results separate
from physical hardware checks.

Before 1.0, minor versions can change paths or behavior. I’ll reserve 1.0 for
a documented compatibility policy and a repeatable install, upgrade and
recovery path.

## Earlier releases

The original tags, attachments and hashes are retained. The catalog records
their URLs at publication. The setup tools fetch the same filenames from the
current repository. For 0.6.0, 0.7.0 and 0.8.0 the manifest records the
original commit. The catalog’s `identity_corrected_source_commit` identifies
the corresponding tag commit after a metadata correction. Use the manifest’s
own identity to verify the archive and the corrected commit to inspect the
tagged source.
