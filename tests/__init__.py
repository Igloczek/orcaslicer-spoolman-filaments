"""Tests. Run: python3 -m unittest discover -s tests -t .

They test the package in src/. With SPOOLMAN_PLUGIN_BUNDLE set to a file scripts/build.py built,
every module of the package is that file instead, so the same tests check the plugin users install.
"""

import importlib.util
import os
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

if os.environ.get("SPOOLMAN_PLUGIN_BUNDLE"):
    _spec = importlib.util.spec_from_file_location("spoolman_for_orcaslicer", os.environ["SPOOLMAN_PLUGIN_BUNDLE"])
    _bundle = importlib.util.module_from_spec(_spec)
    sys.modules["spoolman_for_orcaslicer"] = _bundle
    for _module in (SRC / "spoolman_for_orcaslicer").glob("*.py"):
        sys.modules[f"spoolman_for_orcaslicer.{_module.stem}"] = _bundle
    _spec.loader.exec_module(_bundle)
