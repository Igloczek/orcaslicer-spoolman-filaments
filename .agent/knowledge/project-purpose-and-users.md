# What the plugin is and who runs it

Spoolman for OrcaSlicer makes every active Spoolman spool an OrcaSlicer filament preset named with the grams left, syncs filament settings both ways through Spoolman extra fields, and books each print's filament to its spool. It is a rewrite (ffb6502, 2026-12-11) of Pablo Saura's orcaslicer-spoolman-filaments, published as `Igloczek/spoolman-for-orcaslicer`, detached from the original's fork network, MIT (LICENSE credits the original).

The maintainer uses it daily with a Klipper printer and an OrcaSlicer 2.6 nightly, so the "printer measures it" booking mode and live updates get the most real-world use. Users on OrcaSlicer 2.5 or non-Klipper printers are the reason for the 2.5 fallbacks and the slicer's-estimate booking (`2026-12-11-two-booking-modes.md`).

0.1.0 (2026-12-11) is the first release; see `2026-12-11-version-0x-until-orcaslicer-2-6.md`.
