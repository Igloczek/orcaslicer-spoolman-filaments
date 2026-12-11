"""Thin wrappers over OrcaSlicer's plugin API."""

from __future__ import annotations

from typing import Any

from .catalog import Catalog, SystemFilament
from .config import PLUGIN_NAME
from .log import log
from .spoolman import SpoolmanError
from .values import first_value

try:
    import orca
except ImportError:  # tests and tooling import everything but the OrcaSlicer part
    orca = None


def system_catalog() -> Catalog:
    collection = orca.host.preset_bundle().filaments
    filaments = []
    for name in collection.preset_names():
        preset = collection.find_preset(name)
        if preset is not None and preset.is_system and preset.is_visible:
            filaments.append(
                SystemFilament(
                    name,
                    first_value(preset.config_value("filament_vendor")),
                    first_value(preset.config_value("filament_type")),
                    bool(preset.is_compatible),
                )
            )

    def config_of(name: str) -> dict[str, str]:
        preset = collection.find_preset(name)
        return {key: preset.config_value(key) for key in preset.config_keys()}

    return Catalog(filaments, config_of)


def can_drive_orca() -> bool:
    """True when this OrcaSlicer lets plugins run its commands (orca.host.tools: builds after 2.5.3)."""
    return callable(getattr(getattr(getattr(orca, "host", None), "tools", None), "call", None))


def run_command(name: str, args: dict) -> Any:
    """Run an OrcaSlicer command and wait for it."""
    result = orca.host.tools.call(name, args)
    if isinstance(result, dict) and result.get("status") == "running" and result.get("job"):
        result = orca.host.tools.call("app_wait", {"for": "job", "job": result["job"]})
    if isinstance(result, dict) and result.get("status") == "blocked_by_dialog":
        raise SpoolmanError(f"{name} is waiting for a dialog")
    if isinstance(result, dict) and (result.get("isError") or result.get("status") == "error"):
        raise SpoolmanError(f"{name} failed: {result.get('error') or result.get('message') or result}")
    return result


def message(text: str, icon: str = "info") -> None:
    try:
        orca.host.ui.message(text, title=PLUGIN_NAME, icon=icon)
    except Exception as exc:  # a message box must never break a sync
        log(f"message failed: {exc}: {text}")


def notify(text: str) -> None:
    try:
        levels = getattr(orca.host.ui, "NotificationLevel", None) or orca.NotificationLevel
        orca.host.ui.push_notification(levels.Info, text)
    except Exception as exc:
        log(f"notification failed: {exc}: {text}")


def event_name(event: Any) -> str:
    name = getattr(event, "name", None)
    return str(name) if name else str(event).rsplit(".", 1)[-1]
