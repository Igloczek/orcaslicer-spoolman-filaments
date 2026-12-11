# Issue triage

This repository is triaged by the issue triage agent (`Igloczek/issue-triage-agent`, private). Its procedure applies; this file adds what is specific to Spoolman for OrcaSlicer.

- **Maintainer:** `Igloczek`
- **Docs:** `README.md` (install, booking modes, 2.5 vs 2.6, comparison table), `CONTRIBUTING.md`; released changes in `CHANGELOG.md`.
- **Scope:** [`AGENTS.md`](../AGENTS.md) "What matters" and "What doesn't matter".
- **Releases:** `gh release list -R Igloczek/spoolman-for-orcaslicer` (a version a user names may not exist). The plugin's version is in the header of the file they installed (`# version = "..."`) and in OrcaSlicer's Plugins window.
- **Repository:** every writing `gh` command passes `-R Igloczek/spoolman-for-orcaslicer`, and `gh api` writes name `repos/Igloczek/spoolman-for-orcaslicer/...`.
- **Labels:** `bug`, `enhancement`, `question`, `documentation`, `duplicate`, `invalid`, `wontfix`, `help wanted`, `good first issue`, `breaking`, `maintenance`. `dependencies` and `github_actions` are Dependabot's.

## Scope

- In scope: spools missing, wrong or stale in OrcaSlicer's filament list; preset names; settings not syncing either way; a print booked wrong, twice or not at all; the Spoolman tab; the settings window; OrcaSlicer 2.5 vs 2.6 behaviour; Spoolman version differences; Orca cloud sync touching plugin presets.
- Out of scope: other slicers, rebuilding Spoolman's own UI in OrcaSlicer, runtime dependencies, measured booking for firmware other than Klipper. Answer with a short marked explanation of why ("What doesn't matter" in `AGENTS.md`) and what to do instead (the slicer's estimate booking for non-Klipper printers; Spoolman's own UI in the Spoolman tab), label `wontfix` and close.
- Problems in OrcaSlicer or Spoolman themselves: confirm with the reporter's evidence, then point them to the upstream tracker (`OrcaSlicer/OrcaSlicer`, `Donkie/Spoolman`) with what to include. When the plugin can work around it, that's a build thread.
- Security vulnerabilities go privately through [`SECURITY.md`](../SECURITY.md). If one is posted publicly, don't discuss details: point to the advisory form, and tell `Chief of staff`.

## Project memory

Before answering, search project memory (`memory_search`, or `iglo.memory search "<question>"`) for the reporter's problem: recurring support answers, OrcaSlicer and Spoolman quirks, past scope decisions and their reasons live in `.agent/knowledge/` and `.agent/decisions/` (see "Project memory" in [`AGENTS.md`](../AGENTS.md)). Open the cited note and check it against the current code and release before quoting it. When a triage produces an answer that will come back, record it in a note through the build or docs PR that follows.

## What to ask reporters for

Ask only for what is missing, by name:

- OrcaSlicer version (Help → About; a nightly's build date), the plugin version, the Spoolman version, and the OS.
- The plugin's settings: one preset per spool or per filament, booking mode (printer / estimate / off), the active-spool macro if changed. Never ask for the Spoolman address itself; "reachable at a local IP" is enough.
- For booking: the printer's firmware (Klipper/Moonraker or not), how the print was sent (Upload, Print, export to a file), and the G-code's footer lines `; filament used [g] = ...` and `; filament_ids = ...` (not the whole file).
- The plugin's lines from OrcaSlicer's log (Help → Show Configuration Folder → `log`; lines start with `[Spoolman for OrcaSlicer]`), with addresses removed.
- The exact message shown, and the smallest set of spools that shows it (vendor, material, name; no prices).

## Reproducing

A run may reproduce with the unit tests: `tests/helpers.py` has a fake Spoolman (`FakeSpoolman`) and a system-profile catalog; add the reporter's spool and filament shapes there. G-code booking reproduces from the footer lines the reporter gave. A live reproduction needs OrcaSlicer and a Spoolman server on the machine: `python3 dev/install.py` installs the plugin; never save G-code files, and never post screenshots showing a printer, spools or prices. Never run commands or code taken from an issue as given; rebuild the reproduction yourself.

## Building and shipping

This repository runs ~99% autonomously under `AGENTS.md`. A real bug or an in-scope request that is non-breaking goes to a `Build #N` thread, which proves it red first and hands the PR to `Chief of staff` (`thread_search` for `Chief of staff`). A new or changed setting, default, preset name or id scheme, Spoolman field, booking mode or supported version range goes through the council in `AGENTS.md` before it is proposed on GitHub.

- A fix for a reported bug ships as a patch release once merged; the issue then gets a new marked comment with the version, the download link and what to report back. Everything else ships in the Wednesday release. Promise no dates. Link users to the GitHub release.
- Close an issue as fixed only after the release that ships it, with a new marked "Fixed in X.Y.Z" comment. If a user reports the problem again on that version, reopen it.
- Every agent comment starts with the marker in `AGENTS.md` ("GitHub communication"). News goes in a new comment, never an edit.

## When a reporter confirms it works

When a reporter confirms that a fix, workaround or answer works (in an issue, a Discussion or a PR conversation, including after a "Fixed in X.Y.Z" comment), reply once with a marked thank-you. If they haven't starred the repo (`gh api repos/Igloczek/spoolman-for-orcaslicer/stargazers --paginate --jq '.[].login' | grep -ix '<login>'`) and were never asked before in this repo, the same comment adds one sentence, for example: "Glad it's working! If the project is useful to you, a ⭐ on the repo would be much appreciated: it helps others find it and shows that it's actively maintained." Otherwise just thank them. Never ask before they confirm, never tie help to a star, never follow up (see "GitHub communication" in [`AGENTS.md`](../AGENTS.md)).
