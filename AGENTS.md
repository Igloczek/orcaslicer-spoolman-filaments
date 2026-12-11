# AGENTS.md

Spoolman for OrcaSlicer is an OrcaSlicer plugin that turns Spoolman spools into filament presets, syncs their settings both ways and books filament use to the right spool.

## North star

A user installs one file, points it at Spoolman, and from then on picks spools in OrcaSlicer's filament list with the grams left in the name. Nothing they made by hand is ever touched, and every print is booked once to the right spool.

## Working rules

- The plugin is the package in `src/spoolman_for_orcaslicer/`, with no dependencies beyond Python's standard library and OrcaSlicer's `orca` module. Keep it that way: OrcaSlicer installs it as one file, which `scripts/build.py` bundles into `dist/` (gitignored). Modules import each other's names unrenamed (`from .naming import Target`), and no two modules define the same top-level name; the build refuses both.
- Only `orca_host`, `app` and `plugin` touch `orca`. Everything else stays plain Python, tested without OrcaSlicer.
- `scripts/verify` is the one verification entrypoint and runs what CI runs (ruff check, ruff format --check, the tests, the build, and the tests again against the built file). Push only locally green code; don't use CI as a test loop.
- Code changes go through a PR with a regression test. Red first: the test fails on `main` before the fix.
- Support OrcaSlicer 2.5 and newer. Features that need 2.6 (live updates, the Spoolman tab) degrade quietly on 2.5.
- Spoolman's API differs between releases (0.23 replaces a filament's `extra` on PATCH; newer releases merge it). Read, merge, then write.
- Never save G-code files while testing in OrcaSlicer, and never show a user's printer, spools or prices in public screenshots.
- No secrets in commits, tests, logs or GitHub.
- Every writing `gh` command passes `-R Igloczek/spoolman-for-orcaslicer`.

## GitHub communication

Every comment an agent posts starts with:

```markdown
<!-- triage-agent -->

> 🤖 **AI agent reply.** This is automated delivery, not the maintainer. They may check this issue later.
```

News (a release, a request to test, closing) goes in a new comment; never edit an earlier one.

## Releases

- 0.x until OrcaSlicer 2.6 ships and every feature is tested on it; then 1.0.0, which needs the maintainer.
- A fix for a bug a user reported ships at once as a patch release.
- A `Release X.Y.Z` PR sets `version` in `pyproject.toml` (the build writes it into the plugin's header), and adds a `CHANGELOG.md` section (`## X.Y.Z - YYYY-MM-DD`, `### Added` / `### Changed` / `### Fixed`, user language, credit reporters).
- After it merges: `git tag vX.Y.Z <sha> && git push origin vX.Y.Z` (never `--tags`, never move a pushed tag). `.github/workflows/release.yml` checks the version, runs `scripts/verify` and publishes the GitHub release with the built plugin and the changelog section as notes.

## Dependencies

Dependabot keeps the GitHub Actions current (pinned to SHAs). There are no runtime dependencies to update.
