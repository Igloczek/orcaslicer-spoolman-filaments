# Plugin presets and OrcaSlicer's cloud sync

A user preset in OrcaSlicer has a `.info` file next to its `.json`; signed in to the Orca cloud, OrcaSlicer syncs presets by it (`presets.py`):

- A preset the plugin creates gets **no `.info`**: OrcaSlicer uploads it as new. A `setting_id` without `sync_info` would look uploaded already, and the cloud sync would delete it as removed elsewhere.
- Updating a preset that has a `setting_id` sets `sync_info = update` and a new `updated_time`; removing one sets `sync_info = delete`, so the cloud copy goes too.
- Presets the plugin didn't write are never changed (`is_ours`: only a preset whose `filament_id` starts with `SPOOLMAN_`).
- Preset names may not contain `@` (it ties a preset to the printer named after it) or characters file systems reserve (`safe_name`); a name that matches a system preset gets the Spoolman id added (`unique_names`).
