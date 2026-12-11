# How OrcaSlicer installs Python plugins, and why the plugin is built into one file

Checked against OrcaSlicer `main` (nightly, after #17281 "Install Python plugin wheels with uv", 2026-11-20) and `v2.5.3`, in `src/slic3r/plugin/`:

- **Single `.py`:** the PEP 723 block (`# /// script` … `# ///`) is read by a small TOML subset parser (`PluginFsUtils.cpp`, `read_python_plugin_metadata`). Under `[tool.orcaslicer.plugin]` it reads only `name`, `description`, `author`, `version`; other keys (an icon, an id) are ignored. A file without `name` fails to install. The plugin's key is the file stem (`spoolman_for_orcaslicer`), its install folder `orca_plugins/<file name>/`, its storage `orca_plugins/plugin_data/<key>/`.
- **Extra `.py` files next to it are refused** ("Plugin directory contains multiple .py files"), and "Install local plugin" copies only the one file.
- **`.whl`:** metadata from `METADATA` (`Name`, `Version`, `Summary`, `Author` — not `Author-email`), imported as a real package. But the plugin key comes from the wheel's file name, which includes the version: each release would install as a new plugin with new settings, storage and permissions. 2.5.3 extracts a wheel once and never refreshes it.

So the source is a package (`src/spoolman_for_orcaslicer/`) and `scripts/build.py` bundles it into `dist/spoolman_for_orcaslicer.py`, writing the header from `pyproject.toml` (PR #3). The plugin's earlier key `spoolman_filaments` is taken over once (`LEGACY_KEYS`): its settings and state are copied.
