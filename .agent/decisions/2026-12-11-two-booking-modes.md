# Book filament use two ways: printer-measured or the slicer's estimate

**Decision:** the setting "Book filament used to the spool" offers `printer` (default: the G-code names the spool with `SET_ACTIVE_SPOOL`, Moonraker books what was extruded), `estimate` (the slicer's estimate is booked to Spoolman when the G-code is exported or sent, once per G-code) and `off`. It replaced the boolean `set_active_spool`, which `Plugin.settings()` migrates.

**Why:** the maintainer, 2026-12-11 (7941f10): competitors book the estimate from OrcaSlicer itself, which looked like a missing feature; Klipper users get exact numbers, everyone else still gets the estimate.

**How to apply:** printer-measured stays the default. Don't add a third mode or change these values without the council (they're public API).
