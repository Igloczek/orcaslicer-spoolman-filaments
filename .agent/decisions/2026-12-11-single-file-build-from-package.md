# Source is a package; releases ship one built file

**Decision:** the plugin's source is `src/spoolman_for_orcaslicer/` (one module per concern, assets as files); `scripts/build.py` bundles it into `dist/spoolman_for_orcaslicer.py`, and releases attach that file. The tests run against the package and again against the built file (`SPOOLMAN_PLUGIN_BUNDLE`).

**Why:** the maintainer, 2026-12-11 (PR #3), didn't want a 1,700-line single source file. A wheel can't replace the single file (`knowledge/orcaslicer-plugin-packaging.md`).

**How to apply:** modules import each other's names unrenamed and never define the same top-level name; the build fails otherwise. The version lives only in `pyproject.toml`.
