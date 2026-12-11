# Filament retraction, z-hop and wipe overrides sync through Spoolman

**Decision:** the filament-level overrides (retraction length and speeds, minimum travel, retract on layer change, extra length on restart, wipe and wipe distance, retract before wipe in %, z-hop height and type, lift above/below, lift enforcement) are in `config.SYNCED`. An empty Spoolman field means no override: the plugin writes nothing, and clearing the value in OrcaSlicer clears the field.

**Why:** requested 2026-12-11 so retraction tuned per filament lives in Spoolman with the rest of the filament's settings. Existing values in Spoolman must never be overwritten by an empty OrcaSlicer value.
