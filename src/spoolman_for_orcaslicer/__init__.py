"""Spoolman for OrcaSlicer.

Every active Spoolman spool becomes an OrcaSlicer filament preset named after
the spool and the filament left ("JAYO PLA+ Black · 550 g"), so the
sidebar's own filament list is the spool picker. Presets start from the
closest OrcaSlicer system profile, take Spoolman's data and "orca_<setting>"
extra fields, and write settings edited in OrcaSlicer back to Spoolman.
Sliced G-code names the spool (SET_ACTIVE_SPOOL), so Moonraker books the
filament used to it. A "Spoolman" tab shows Spoolman's own web UI.

Only orca_host, app and plugin use OrcaSlicer's API; the other modules are
plain Python, tested in tests/ without OrcaSlicer.
https://github.com/Igloczek/spoolman-for-orcaslicer
"""
