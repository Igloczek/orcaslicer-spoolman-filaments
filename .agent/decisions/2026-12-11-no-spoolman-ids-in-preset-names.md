# Preset names carry no Spoolman ids, unless two would clash

**Decision:** per-spool presets are named `<vendor> <material> <name> · <grams> g` (grams rounded to 50), per-filament presets `<vendor> <name>` or their shared `orca_profile` label. A Spoolman id (`#<id>` before " · ") is added only when two presets would get the same name, or one would match a system preset's name (`unique_names`).

**Why:** the maintainer, 2026-12-11 (e33e803): ids in every name were noise he never asked for; they're needed only to tell duplicates apart.

**How to apply:** identity lives in the filament id (`SPOOLMAN_S<spool>` / `SPOOLMAN_<filament>`), never in the name, so renames are safe. Naming changes are public API (council).
