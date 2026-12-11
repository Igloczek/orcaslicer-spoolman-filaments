# Changelog

## 0.1.0 — 2026-12-11

Renamed to **Spoolman for OrcaSlicer** and rewritten. A preview: it needs
OrcaSlicer 2.5 or newer, and a 2.6 nightly build for live updates and the
Spoolman tab. 1.0.0 follows once OrcaSlicer 2.6 is released and every
feature is tested on it. Installing it takes over
the settings of Spoolman Filaments; disable the old plugin afterwards and pick
**Set active Spoolman spool** under Others > Slicing Pipeline Plugin.

- One preset per spool (the default), named with the filament left, e.g.
  `JAYO PLA+ Black · 550 g`; two spools that would share a name get their
  Spoolman id. Spoolman ids are gone from names otherwise. A sync you start keeps running every
  5 minutes, renaming presets whose grams changed and moving the filament
  slots along. The startup sync never renames; it says when names are stale.
- Spoolman tab: Spoolman's web UI next to Prepare, Preview and Device.
- Booking filament to spools, your choice: the printer measures it (Klipper,
  via `SET_ACTIVE_SPOOL`), or the slicer's estimate is deducted when the
  G-code is exported or sent, for any printer, once per G-code.
- Active spool: sliced G-code gets `SET_ACTIVE_SPOOL ID=<spool>` for the
  spool of each Spoolman preset in the print (configurable command).
- Retraction overrides in Spoolman: deretraction speed, travel threshold,
  retract on layer change, extra length on restart, wipe, wipe distance,
  retract amount before wipe, z-hop height and type, lift above/below and
  surfaces. An empty field means no override.
- Shared settings: filaments with the same "Orca: Profile" value share them.
- Presets are loaded into, renamed in and removed from the running
  OrcaSlicer, with no restart (OrcaSlicer 2.6 nightly).
- Fix: saving a preset in OrcaSlicer wiped the filament's other extra fields
  in Spoolman 0.23 and older, which replace `extra` as a whole. The plugin
  now sends the full set.
- Fix: `PLA+` and other "plus" materials got no preset.
- Fix: the plugin failed to load on OrcaSlicer 2.5 without the threading
  permission.
- New icon and a reworked settings window.

## Spoolman Filaments (the old plugin, numbered on its own)

### 0.1.1 — 2026-10-08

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

### 0.1.0 — 2026-10-08

- First release: one OrcaSlicer filament profile per Spoolman filament, built
  from the closest system profile and Spoolman's data.
- Edits saved in OrcaSlicer are written back to Spoolman's `orca_<setting>`
  extra fields, which the plugin creates when missing.
- Syncs on demand and, optionally, when OrcaSlicer starts.
- Follows the Orca cloud's rules: new profiles get uploaded, updates pushed,
  removed ones deleted from the cloud.
