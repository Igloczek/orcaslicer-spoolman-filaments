# AGENTS.md

Spoolman for OrcaSlicer is an OrcaSlicer plugin that turns Spoolman spools into filament presets, syncs their settings both ways and books filament use to the right spool.

## North star and autonomy

A user installs one file, points it at Spoolman, and from then on picks spools in OrcaSlicer's filament list with the grams left in the name. Nothing they made by hand is ever touched, every print is booked once to the right spool, and it keeps working on every upgrade of OrcaSlicer, Spoolman and the plugin. When something cannot work, the plugin says exactly what to change.

This is a slicer plugin, not a nuclear plant: in the worst case a user installs the previous release. The maintainer does not want to study every routine request.

**Default to 99% automation.** Agents own decisions, implementation, pull request review, merging and releases, steered by the **Chief of staff**, without asking the maintainer, as long as a change:

1. **is not breaking** for existing users (settings and their defaults, preset names and `SPOOLMAN_` filament ids, the `orca_*` Spoolman extra fields, the plugin's name and file name, its stored state, and the supported OrcaSlicer and Spoolman versions keep working unchanged),
2. **does not drastically change UX** (opt-in settings or clear, non-disruptive refinements), and
3. **cannot make quality worse** (proven by red-first tests and the full `scripts/verify` on the exact head; no brittle hacks, leaked secrets, runtime dependencies or bloat).

## What matters

**The filament list is the spool picker.** The top priority:

- One preset per active spool, named `<vendor> <material> <name> · <grams> g`, kept current while OrcaSlicer runs; slots follow a renamed preset. One preset per filament is an option. Spoolman ids appear in a name only when names would collide.
- New presets start from the closest OrcaSlicer system profile.
- Settings sync both ways for the keys in `config.SYNCED` (flow, pressure advance, temperatures, fans, retraction, z-hop, wipe, density, cost, notes); an empty Spoolman field means no override. Filaments with the same `orca_profile` value share their settings.
- Filament used is booked to the spool: measured by the printer (Klipper/Moonraker, `SET_ACTIVE_SPOOL` in the G-code) or the slicer's estimate on export, for any printer. Never twice for the same G-code.
- The Spoolman tab shows Spoolman's own web UI inside OrcaSlicer.

**Running well inside OrcaSlicer:**

- Presets the user made are never touched; only files the plugin wrote (`is_ours`) are changed or removed. Orca cloud sync must not see a plugin preset as deleted elsewhere.
- Only the `SYNCED` keys are ever read from Spoolman, so whoever can edit Spoolman can't put G-code into every print.
- A failed sync or booking never blocks slicing or an export; the user gets one clear message.

**Constraints:**

- OrcaSlicer 2.5 and newer. Features that need 2.6 (live updates, the Spoolman tab) degrade quietly on 2.5. 1.0.0 comes once OrcaSlicer 2.6 ships and every feature is tested on it.
- Spoolman 0.23 and newer. Its API differs between releases (0.23 replaces a filament's `extra` on PATCH; newer releases merge it): read, merge, then write.
- One installed file, no dependencies beyond Python's standard library and OrcaSlicer's `orca` module.

## What doesn't matter

Don't add these, and don't suggest them as gaps to close:

- Other slicers (PrusaSlicer, Bambu Studio, Cura). The plugin is built on OrcaSlicer's plugin API.
- Rebuilding Spoolman's own UI (spool editing, inventory, reports) in OrcaSlicer. The Spoolman tab shows Spoolman itself.
- Runtime dependencies or a pip-installed package. OrcaSlicer installs one `.py` file.
- Measured booking for firmware other than Klipper. The slicer's estimate covers every other printer.

## Working rules

- Code changes go through a PR with a regression test.
- The plugin is the package in `src/spoolman_for_orcaslicer/`. OrcaSlicer installs it as one file, which `scripts/build.py` bundles into `dist/` (gitignored); a `.whl` is no option, because OrcaSlicer keys a wheel plugin by its file name, version included. Modules import each other's names unrenamed (`from .naming import Target`), and no two modules define the same top-level name; the build refuses both.
- Only `orca_host`, `app` and `plugin` touch `orca`. Everything else stays plain Python, tested without OrcaSlicer.
- Requirements and commands are in [CONTRIBUTING.md](./CONTRIBUTING.md). `scripts/verify` is the one verification entrypoint, and CI runs the same checks: ruff check, ruff format --check, the tests, the build, and the tests again against the built file (`SPOOLMAN_PLUGIN_BUNDLE`). Push only locally green code; don't use CI as a test loop.
- Testing in a real OrcaSlicer: `python3 dev/install.py` builds and installs the plugin. Never save G-code files: G-code reaches a printer only through OrcaSlicer's Upload or Print. Never show a user's printer, spools, prices or addresses in screenshots, logs or GitHub.
- The README comparison table is fair to other projects: a cell about another plugin comes from its code or docs, a `?` where unverified. Never copy code from a GPL project (Spooler is GPL) into this MIT one.
- **No red CI.** Every push (a branch, a PR update, a rebase, a release commit, a tag) has passed the full `scripts/verify` on that exact head with a clean working tree. A red run after a push is a miss: the hand-off to `Chief of staff` says which check failed, why the local run didn't catch it, and what closes the gap.
- Every writing `gh` command passes `-R Igloczek/spoolman-for-orcaslicer` (`gh pr create`/`merge`/`comment`, `gh issue comment`/`edit`/`close`, `gh release create`/`edit`), and every `gh api` write names `repos/Igloczek/spoolman-for-orcaslicer/...`.
- No secrets in commits, tests, logs or GitHub. Scrub user-supplied config, Spoolman addresses and logs before quoting them.
- Standing docs (`README.md`, `CHANGELOG.md`, `AGENTS.md`, `CONTRIBUTING.md`, `.github/triage.md`) record what changed and why, never how it was decided: no models, council rounds or agent process. That belongs in the hand-off to `Chief of staff`.

## Every bug improves the test suite

A bug that reached a user is also a bug in the suite: it let it through. Fix both.

- **Red first.** Write the regression test before the fix and see it fail on `main`, then fix and see it pass. A test that was never red proves nothing. The hand-off names it.
- **Close the gap, not only the case.** Ask why the suite missed it (a Spoolman response shape `FakeSpoolman` never returns, an OrcaSlicer G-code format the fixtures don't have, a 2.5-only path) and extend the fixtures in `tests/helpers.py` so the whole class is covered.
- **Test where the bug lives:** `tests/test_sync.py`, `test_gcode.py`, `test_catalog.py`, `test_values.py` for plugin logic; `test_build.py` for the bundle; a live check in OrcaSlicer (`dev/install.py`) for what only OrcaSlicer shows, recorded in the PR.
- **Never weaken the suite to pass.** Don't delete, loosen or skip a test. A flaky test is a bug of its own.

## API changes go through a council

The public API is everything a user configures or relies on: the settings and their defaults; preset names and the `SPOOLMAN_S<spool>` / `SPOOLMAN_<filament>` filament ids; the Spoolman extra fields the plugin creates (`orca_*`, `orca_profile`) and the `SYNCED` key list; the default active-spool macro; the booking modes; the plugin's name, key and file name; and the supported OrcaSlicer and Spoolman versions. These cannot be taken back without breaking someone, so no shape ships on one agent's judgement.

- **Any agent that adds or changes the API convenes a council before building it.** `Chief of staff` delegates the design and its council to a new thread. The council is an adversarial reviewer: `delegate_task` with `target: {providerInstanceId: "claudeAgent", model: "claude-opus-5-5", options: {effort: "high"}}` and `role: "review"`. Brief it with the problem, the request, the code and the settings around it. Don't send your conclusion.
- **Debate until no objection stands.** Answer each objection or change the design, and send the revision back to the same reviewer. When you cannot agree, it goes to the maintainer as a bucket 3 decision.
- **Nothing reaches users before the council.** Don't post an API shape on GitHub, build on it or merge it before agreement. The PR hand-off to `Chief of staff` carries the council record; `Chief of staff` merges no API change without one.

## Who decides what ships

1. **Agents decide, merge and ship (~99%).** Bug fixes, support for new OrcaSlicer and Spoolman releases, opt-in settings with agreed defaults, docs, dependency bumps, refactors and non-disruptive refinements, proven with red-first tests and the full `scripts/verify`.
2. **Agents decide after a council.** Any change to the public API (above). Once the council agrees and the change is non-breaking, it ships like bucket 1.
3. **The maintainer decides (~1%).** Breaking changes, 1.0.0 and other majors, drastic UX changes, quality risks (a runtime dependency, dropping a supported OrcaSlicer or Spoolman release) and unresolved council questions. Only `Chief of staff` escalates, in chat, never on GitHub: the problem, the options, a recommendation and one yes/no question.

## Project memory

Project facts and past decisions that the code and this file don't show live in `.agent/knowledge/` (one fact per file) and `.agent/decisions/` (one decision per file, `YYYY-MM-DD-<slug>.md`, dated when it was made, with its reason). `iglo.memory` indexes them into `.agent/memory-vectors/`. Rules stay in this file; memory holds facts and decisions.

- **Search before guessing.** Before guessing a project fact (why a setting, name or scope call is the way it is, what a user was told before) or asking the maintainer, search memory (`memory_search`, or `iglo.memory search "<question>"`), then open the cited file and check it against the code: results can be stale.
- **Record what is durable.** A thread that learns something a later thread will need again (a decision and its reason, a lesson from a bug or a failed approach, a support answer that will come back, an OrcaSlicer or Spoolman quirk) adds or updates a note in the same PR, citing the PR, issue or commit it comes from. Correct or delete a note that turns out wrong.
- **Commit the vectors.** After editing notes, run `iglo.memory prepare` and commit `.agent/memory-vectors/` with them. `.agent/memory-index/` is a local cache and stays ignored.
- **The daily sweep fills gaps.** It adds a note for any merged decision, scope call, or OrcaSlicer/Spoolman quirk that has none yet.
- **The weekly run prunes.** Its refactor round corrects or deletes notes that the code, a release or a later decision has made wrong. When notes change, it runs `iglo.memory prepare` and `iglo.memory gc` and commits `.agent/memory-vectors/`.
- **The repository is public.** Notes ship publicly and their text is sent to an embedding provider: no secrets, tokens, private data about the maintainer or users (their printers, spools, Spoolman addresses), internal machine names, hostnames, IPs or local paths. Public issue and PR links are fine.

## Chief of staff

A standing pinned thread titled `Chief of staff` owns day-to-day delivery. It makes sure the job gets done; it does not do the job itself. Scheduled tasks feed it:

- `Chief of staff (daily sweep)`, 09:30: open PRs and issues, `main` CI, security alerts, the upstream watch ("Dependencies, vulnerabilities and upstream") and notes for merged decisions and quirks that have none ("Project memory").
- `Issue triage (GitHub webhook)`: one `Triage #N` thread per new issue or comment, following [`.github/triage.md`](.github/triage.md).
- `PR review (GitHub webhook)`: one `PR #N` thread per PR event from anyone but the maintainer, Dependabot included.
- `Weekly maintenance + release (Wednesday)`, 10:00: a refactor round on the week's code and stale memory notes ("Project memory"), dependency bumps, the security audit, the upstream OrcaSlicer/Spoolman review, then the weekly release ("Releases").

Rules:

- **`Chief of staff` delegates every hands-on task** (code, docs including `AGENTS.md`, release work, GitHub comments, CI fixes, investigations, councils) to its own top-level worktree thread (`thread_launch`) or a scheduled task, never a `delegate_task` child: stopping `Chief of staff` would kill it. It keeps reading threads, PRs, CI and issues; deciding; briefing and steering threads; reviewing each PR's design and diff; merging a reviewed PR whose checks pass; settling threads; talking to the maintainer.
- **Report in only when it matters.** Every thread messages `Chief of staff` (`thread_send`) only when finished, blocked, failed or needing a decision, in one or two lines (PR or issue link, head SHA, checks, result or question; the council record for an API change). No start messages or chatter. Every brief that creates a thread includes this step.
- **Every brief carries the memory step.** Each brief `Chief of staff` writes, and each scheduled task's prompt, tells the thread to search project memory before guessing a fact or asking, and to record what it learned that is durable, with `iglo.memory prepare`, in its PR ("Project memory").
- **Never wait on a PR you haven't looked at.** Before ending a turn, run `gh pr list -R Igloczek/spoolman-for-orcaslicer --state open` and read the threads you depend on.
- **Threads settle themselves** (`thread_organize` `settle`) once their work is merged, released or handed off with nothing left to do.
- **No sister project.** This repository has no sister project, so new maintainer rules go only into this `AGENTS.md`.

## GitHub communication

Every comment an agent posts starts with:

```markdown
<!-- triage-agent -->

> 🤖 **AI agent reply.** This is automated delivery, not the maintainer. They may check this issue later.
```

- **Lead the communication.** State the concrete result and the next step: what shipped (version), what to install, what to report back. No "we're working on it" comments: if nothing concrete happened yet, post nothing.
- **Notify, don't rewrite.** GitHub notifies new comments, not edits. News (a release, a request to test, closing) goes in a new comment; never edit an earlier one to add news or mentions.
- **Never merge an external contributor's PR silently:** post a marked thank-you comment saying what happened and the version it ships in.
- **Ask for a star once, after a confirmed fix.** When a reporter confirms that a fix, workaround or answer works, check whether they already starred the repo (`gh api repos/Igloczek/spoolman-for-orcaslicer/stargazers --paginate --jq '.[].login' | grep -ix '<login>'`). If not, the marked thank-you also asks, in one short polite sentence, for a ⭐ if the project helped them; if they have, just thank them. At most once per user in this repo (check their earlier threads), never before they confirm or in the fix PR, never as a condition for help, and never followed up. The project is free, and stars are its most visible public signal of quality and support.

## Releases

- **0.x until OrcaSlicer 2.6 ships** and every feature is tested on it; then 1.0.0, which needs the maintainer. 0.x releases are normal releases, not pre-releases: the version says it's a preview.
- **A merged fix for a bug a user reported, or one that breaks users, ships at once** as a patch release. The issue gets a new marked comment with the version, the download link (`https://github.com/Igloczek/spoolman-for-orcaslicer/releases/latest/download/spoolman_for_orcaslicer.py`) and what to report back.
- **Everything else** (dependency bumps, refactors, features, docs) ships in the Wednesday weekly release when anything users feel changed since the last tag: minor if it adds a feature, patch otherwise. Internal-only changes (CI, tooling, refactors users can't see) don't need a release of their own.
- **Mechanics.** A `Release X.Y.Z` PR sets `version` in `pyproject.toml` (the build writes it into the plugin's header) and adds the `CHANGELOG.md` section (`## X.Y.Z - YYYY-MM-DD`, `### Added` / `### Changed` / `### Fixed`, user language, crediting reporters and contributors). After it merges, tag the merge commit and push the tag by name (`git tag vX.Y.Z <sha> && git push origin vX.Y.Z`; never `--tags`). `.github/workflows/release.yml` checks the tag matches `pyproject.toml`, runs `scripts/verify` and publishes the GitHub release with the built plugin and the changelog section as notes. Release notes are short and in user language, like v0.1.0's: a one-line lead, bullets that open with a bold user-facing sentence, then how to install.
- **Done** means the release shows the new version with `spoolman_for_orcaslicer.py` attached and marked Latest, and `main` CI is green. Never move or reuse a pushed tag; if the release run fails, fix it on `main` and release the next patch.
- **Close fixed issues only after the release that ships the fix**, with a new marked "Fixed in X.Y.Z" comment (release link, what was verified, and that replying with a problem on that version reopens it).

## Dependencies, vulnerabilities and upstream

- **Dependabot** ([`.github/dependabot.yml`](.github/dependabot.yml)) opens weekly updates for the GitHub Actions (pinned to SHAs) and security updates. There are no runtime dependencies. The `PR review` thread reviews each Dependabot PR and merges it when `scripts/verify` passes on its head and the bump is a safe drop-in.
- **Security**, in the daily sweep and the weekly run: `gh api repos/Igloczek/spoolman-for-orcaslicer/dependabot/alerts`, `.../code-scanning/alerts` and `.../secret-scanning/alerts`. Both also review what the plugin does with the Spoolman address, any credentials in it, and its network calls (`spoolman.py`): it contacts only the configured Spoolman address (no redirects followed, no other hosts), messages and logs show the address through `redact_url` so `user:password` never reaches a log, and only the `SYNCED` keys are read back from Spoolman's extra fields.
- **Upstream watch**, daily: new OrcaSlicer releases and nightlies (`gh release list -R OrcaSlicer/OrcaSlicer`) and Spoolman releases (`gh release list -R Donkie/Spoolman`) in the last 24 hours. Read the changelog for anything that could affect us: the plugin API (`orca` module, plugin loading, the Pages and slicing-pipeline capabilities), preset files and the G-code footer the booking reads, Spoolman's REST API. Launch a build thread when a fix is needed or a new OrcaSlicer feature lets the plugin do more (in scope per "What matters"). OrcaSlicer 2.6 shipping starts the road to 1.0.0: tell the maintainer.
- **No scheduled GitHub CI beyond CodeQL's weekly run.** Agents run these checks locally; the maintainer doesn't want failed-CI e-mails.
