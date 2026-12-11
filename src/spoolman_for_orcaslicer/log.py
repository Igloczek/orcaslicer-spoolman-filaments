"""Logging to OrcaSlicer's log."""

from __future__ import annotations

from .config import PLUGIN_NAME


def log(message: str) -> None:
    print(f"[{PLUGIN_NAME}] {message}", flush=True)
