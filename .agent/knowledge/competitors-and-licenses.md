# Other Spoolman integrations for OrcaSlicer

The README comparison table covers them; cells come from their code or docs, `?` where unverified.

- **PipSpool** (`Gadonk/pipspool-orcaslicer`): one preset per spool named `(#N) … - PipSpool`, `orca_` extra field keys (shared with this plugin, so its data carries over). Users switching should disable it and delete its presets first.
- **Spooler** (`bloodf/spooler`): **GPL**. Never copy its code into this MIT project; reading it for behaviour is fine.
- **Spoolman Bridge** (`zaosoula/orcaslicer-plugin-spoolman`, MIT): books the slicer's estimate (first footer value only, asks yes/no per print); duplicates process presets.
- **spoolman2slicer** (`bofh69/spoolman2slicer`): a standalone CLI that writes presets from templates.
