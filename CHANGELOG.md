# Changelog

## Unreleased

- New: Spools panel. A spool picker (like Mainsail's) docked under the
  sidebar that puts the spool's profile and colour into a filament slot and
  pins the spool, so the active-spool step names that exact spool.
- New: sliced G-code can set the active Spoolman spool. A slicing pipeline
  step ("Spoolman active spool") adds `SET_ACTIVE_SPOOL ID=<spool>` for each
  Spoolman filament profile in the print, picking the spool of that filament
  that is in use (most recently used, with filament left). The command is
  configurable in the settings window.
- New: shared profiles. Spoolman filaments with the same "Orca: Profile"
  value share one profile; saved edits go to all of them.
- Synced profiles are loaded into (and removed from) the running OrcaSlicer
  through its preset commands, so no restart is needed.
- Fix: filaments with material `PLA+` (or another "plus" type) got no profile;
  they now use the base type's system profiles.
- Fix: the plugin failed to load at startup on OrcaSlicer 2.5 because it
  didn't request the threading permission.
- `dev/install.py` finds OrcaSlicer's folder on macOS.

## 0.1.1 — 2026-10-08

- Security: only the settings the plugin defines are read from Spoolman's
  `orca_<setting>` fields. Before, any such field reached the profile, so
  anyone able to edit Spoolman could add start G-code to every print.
- Security: profile file names built from Spoolman names can no longer contain
  path separators or reserved characters, and are checked to stay in the
  profile folder.
- Profiles you made yourself are never overwritten or deleted, even when one
  has the same name as a Spoolman filament's profile.
- Credentials in the Spoolman address (`https://user:pass@host`) are sent as
  HTTP Basic auth and left out of messages and logs.
- Clearer error when the address answers with something other than Spoolman.

## 0.1.0 — 2026-10-08

- First release: one OrcaSlicer filament profile per Spoolman filament, built
  from the closest system profile and Spoolman's data.
- Edits saved in OrcaSlicer are written back to Spoolman's `orca_<setting>`
  extra fields, which the plugin creates when missing.
- Syncs on demand and, optionally, when OrcaSlicer starts.
- Follows the Orca cloud's rules: new profiles get uploaded, updates pushed,
  removed ones deleted from the cloud.
