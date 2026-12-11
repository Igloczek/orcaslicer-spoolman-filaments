# Spoolman API quirks the plugin works around

- **PATCH replaces `extra` on 0.23.x.** `PATCH /api/v1/filament/{id}` with `{"extra": {...}}` replaces the whole extra dict on Spoolman 0.23.1; newer releases merge it. Writing one field would wipe every other extra field (other tools' too). `Spoolman.set_filament_extra` therefore GETs the filament, merges (a `None` value removes a key), and PATCHes the full dict. `FakeSpoolman` in the tests uses the 0.23 replace semantics on purpose.
- **Extra values are JSON strings**, sometimes encoded more than once by other tools; `values.decode_extra` unwraps up to three levels.
- **Extra fields must exist before they're written.** The plugin creates the `orca_<setting>` fields it syncs (`add_missing_fields`), with Spoolman field types matching `config.SYNCED`; "choice" fields get OrcaSlicer's own values (`CHOICES`), as single choice. Percent settings (`filament_retract_before_wipe`) are stored as the number; OrcaSlicer writes "70%".
- **Booking usage:** `PUT /api/v1/spool/{id}/use` with `{"use_weight": grams}` subtracts from the spool.
- The field keys match PipSpool's (`orca_` prefix), so data PipSpool stored carries over.
