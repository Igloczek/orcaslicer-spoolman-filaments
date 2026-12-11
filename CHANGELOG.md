# Changelog

All notable changes are documented here. This project follows Semantic Versioning.

## 0.1.0 - 2026-12-11

First preview. Needs OrcaSlicer 2.5 or newer; live updates and the Spoolman
tab need a 2.6 nightly build. 1.0.0 follows once OrcaSlicer 2.6 is released
and every feature is tested on it.

### Added

- One preset per spool, named with the filament left, e.g.
  `JAYO PLA+ Black · 550 g`. Names stay current while OrcaSlicer runs and
  filament slots follow a renamed preset. One preset per filament is an
  option.
- Settings sync both ways: flow, pressure advance, temperatures, fans,
  retraction, z-hop and wipe live in Spoolman; edits saved in OrcaSlicer go
  back to it. An empty field means no override.
- New presets start from the closest OrcaSlicer system profile.
- Shared settings: filaments with the same "Orca: Profile" value share them.
- Filament used is booked to the spool: measured by the printer (Klipper,
  `SET_ACTIVE_SPOOL`) or the slicer's estimate on export, for any printer.
- Spoolman tab: Spoolman's web UI next to Prepare, Preview and Device.
- Orca cloud aware; presets you made yourself are never touched.
