# Contributing

Requirements: Python 3.10 or newer and [uv](https://docs.astral.sh/uv/) (for ruff). To try a change in OrcaSlicer, `python3 dev/install.py` copies the plugin into OrcaSlicer's plugin folder.

```sh
scripts/verify   # everything CI runs: ruff check, ruff format --check, unit tests
```

The plugin stays one file with no dependencies beyond Python's standard library and OrcaSlicer's `orca` module.

Keep changes focused and add a regression test for behavior changes. User-facing changes update the README and `CHANGELOG.md`.

By participating, you agree to follow the [Contributor Covenant](https://www.contributor-covenant.org/version/2/1/code_of_conduct/).
