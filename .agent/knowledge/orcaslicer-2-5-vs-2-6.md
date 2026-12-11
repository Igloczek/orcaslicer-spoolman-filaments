# What needs an OrcaSlicer 2.6 nightly, and how the plugin degrades on 2.5

- **Driving OrcaSlicer** (`orca.host.tools.call`: `preset_import`, `preset_delete`, `preset_select`, `filament_list`) exists only on builds after 2.5.3. `orca_host.can_drive_orca()` checks for it. Without it, new and renamed presets load at the next OrcaSlicer start, and the sync report says so (`LIVE_NOTE`).
- **Only threads started by a Script run may drive OrcaSlicer.** That is why "Sync Spoolman" (a Script capability) starts `keep_syncing()`, the 5-minute re-sync (`RESYNC_SECONDS`) that keeps grams in names current and moves filament slots to renamed presets. The startup sync (a timer from `on_load`) can't drive OrcaSlicer; when spools changed it only notifies.
- **The Spoolman tab** uses the Pages capability (`orca.pages`), 2.6 only; on 2.5 it isn't registered.
- **`orca.request_permissions(tools=True)`** raises `TypeError` on builds without the tools permission; the plugin retries with `threading=True` only. Without the threading permission, starting the startup timer fails the load.
- **Booking** needs the process preset's Others > Slicing Pipeline Plugin set to "Set active Spoolman spool" (README "Book filament used"). A process preset still naming an older plugin shows "Plugins required … not activated".
