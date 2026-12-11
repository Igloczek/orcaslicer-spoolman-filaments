# Changelog

All notable changes are documented here. This project follows Semantic Versioning.

## 0.2.1 - 2026-12-11

Settings from Spoolman now really reach OrcaSlicer.

### Fixed

- **Synced settings show up after a sync.** The plugin saved its presets where OrcaSlicer doesn't load them, so after "Updated … restart OrcaSlicer" OrcaSlicer kept the old values, and edits saved in OrcaSlicer never went back to Spoolman. Presets now go where OrcaSlicer looks, and the copies earlier versions left behind are cleaned up on the first sync.
- **The Spoolman tab works with a `user:password@` address.** The embedded page no longer contains your login, which some systems refuse to load; sign in when Spoolman asks.

**Update:** download `spoolman_for_orcaslicer.py` below and install it in OrcaSlicer under **Plugins**, replacing the old one, then run **Sync Spoolman**. Your settings and presets stay.

## 0.2.0 - 2026-12-11

The same plugin on a cleaner base: nothing changes in how it works.

### Changed

- **Built from a tested source.** The plugin file is now built from small, separately tested modules, and every release is tested both as source and as the exact file you download.
- **One link for the newest version.** [`releases/latest/download/spoolman_for_orcaslicer.py`](https://github.com/Igloczek/spoolman-for-orcaslicer/releases/latest/download/spoolman_for_orcaslicer.py) always gets the latest release.

**Update:** download `spoolman_for_orcaslicer.py` below and install it in OrcaSlicer under **Plugins**, replacing the old one. Your settings and presets stay.

## 0.1.0 - 2026-12-11

The first preview: your Spoolman spools, right in OrcaSlicer's filament list.

### Added

- **Pick a spool, not a filament.** Every spool shows up as a preset with the grams left, like `JAYO PLA+ Black · 550 g`.
- **Settings follow the spool.** Temperatures, flow, pressure advance, retraction and more are kept in Spoolman. Change them in OrcaSlicer and they go back to Spoolman.
- **Filament used is taken off the spool.** Klipper users get what the printer actually used; everyone else gets the slicer's estimate.
- **Spoolman inside OrcaSlicer.** A Spoolman tab next to Prepare, Preview and Device.
- **Your own presets are safe.** The plugin never touches presets you made yourself.

**Install:** download `spoolman_for_orcaslicer.py` below and add it in OrcaSlicer under **Plugins**.

Needs OrcaSlicer 2.5 or newer. Live updates and the Spoolman tab need a 2.6 nightly. 1.0.0 comes once OrcaSlicer 2.6 is out and everything is tested on it.
