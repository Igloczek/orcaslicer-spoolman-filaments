"""The capabilities OrcaSlicer loads: Sync Spoolman, Spoolman Settings, the Spoolman tab, booking prints."""

from __future__ import annotations

import threading
from pathlib import Path

from .app import Plugin, keep_syncing, open_settings, push_saved, start_sync
from .gcode import (
    FILAMENT_COLOURS,
    FILAMENT_IDS,
    add_active_spool_to_file,
    book_estimate,
    clean_macro,
    option_in_gcode,
    read_gcode,
    split_list,
)
from .log import log
from .orca_host import can_drive_orca, event_name, notify, orca
from .pages import ICON_SVG, spoolman_tab_html
from .spoolman import Spoolman, SpoolmanError

if orca is not None:

    class SyncAction(orca.script.ScriptPluginCapabilityBase):
        def get_name(self):
            return "Sync Spoolman"

        def on_load(self):
            Plugin.init()
            settings = Plugin.settings()
            if settings["spoolman_url"] and settings["sync_on_startup"]:
                timer = threading.Timer(5.0, start_sync, kwargs={"automatic": True})  # after presets load
                timer.daemon = True
                timer.start()

        def on_unload(self):
            Plugin.stop.set()

        def on_lifecycle_event(self, event, context):
            # May run on any thread: only schedule work here. push_saved skips presets not ours.
            if event_name(event) == "PresetSaved":
                name = str(getattr(context, "name", "") or "")
                if name:
                    timer = threading.Timer(1.0, push_saved, args=(name,))
                    timer.daemon = True
                    timer.start()

        def execute(self):
            Plugin.init()
            start_sync(automatic=False, live=True)
            if can_drive_orca():
                keep_syncing()
            return orca.ExecutionResult.success(
                "Spoolman sync started; it repeats every 5 minutes until OrcaSlicer closes"
            )

    class SettingsAction(orca.script.ScriptPluginCapabilityBase):
        def get_name(self):
            return "Spoolman Settings"

        def on_load(self):
            Plugin.init()
            if not Plugin.settings()["spoolman_url"]:
                open_settings()

        def execute(self):
            Plugin.init()
            open_settings()
            return orca.ExecutionResult.success("Settings opened")

    class SpoolmanTab(orca.pages.PagesPluginCapabilityBase if hasattr(orca, "pages") else object):
        def get_name(self):
            return "Spoolman"

        def get_ui(self):
            Plugin.init()
            return spoolman_tab_html(Plugin.settings()["spoolman_url"])

        def get_icon(self):
            Plugin.init()
            icon = Plugin.storage / "tab-icon.svg"
            if not icon.exists():
                icon.parent.mkdir(parents=True, exist_ok=True)
                icon.write_text(ICON_SVG)
            return str(icon)

    class ActiveSpoolStep(orca.slicing.SlicingPipelineCapabilityBase):
        """Names each print's spools in its G-code, so Moonraker books the filament used to them."""

        def get_name(self):
            return "Set active Spoolman spool"

        def execute(self, ctx):
            if ctx.step != orca.slicing.Step.psGCodePostProcess or not ctx.gcode_path:
                return orca.ExecutionResult.success()
            Plugin.init()
            settings = Plugin.settings()
            if settings["booking"] == "off" or not settings["spoolman_url"]:
                return orca.ExecutionResult.skipped("booking prints to spools is off")
            try:
                ids = split_list(ctx.config_value("filament_ids"))
                colours = split_list(ctx.config_value("filament_colour"))
            except Exception:  # older builds: the config block in the G-code has them
                ids, colours = [], []
            if settings["booking"] == "estimate":
                return self.book_estimate(ctx, settings, ids, colours)
            try:
                added = add_active_spool_to_file(
                    Path(ctx.gcode_path),
                    Spoolman(settings["spoolman_url"], timeout=5),
                    clean_macro(settings["active_spool_macro"]),
                    ids,
                    colours,
                )
            except SpoolmanError as exc:  # never block an export: the print just isn't booked
                log(f"active spool not set: {exc}")
                return orca.ExecutionResult.skipped(f"active spool not set: {exc}")
            if not added:
                return orca.ExecutionResult.skipped("no Spoolman preset with an active spool in this print")
            summary = ", ".join(f"T{tool}: spool {spool}" for tool, spool in added)
            log(f"active spool set in {Path(ctx.gcode_path).name}: {summary}")
            return orca.ExecutionResult.success(f"Active spool set ({summary})")

        def book_estimate(self, ctx, settings, ids, colours):
            path = Path(ctx.gcode_path)
            try:
                lines = read_gcode(path)
                ids = ids or option_in_gcode(lines, FILAMENT_IDS)
                colours = colours or option_in_gcode(lines, FILAMENT_COLOURS)
                booked = book_estimate(
                    lines, Spoolman(settings["spoolman_url"], timeout=5), ids, colours, Plugin.storage / "booked.json"
                )
            except (SpoolmanError, OSError) as exc:  # never block an export: the print just isn't booked
                log(f"filament use not booked: {exc}")
                return orca.ExecutionResult.skipped(f"filament use not booked: {exc}")
            if not booked:
                return orca.ExecutionResult.skipped("nothing to book (no Spoolman spool, or booked already)")
            summary = ", ".join(f"{grams:.1f} g to spool {spool}" for _, spool, grams in booked)
            log(f"booked {path.name}: {summary}")
            notify(f"Spoolman: booked {summary}")
            return orca.ExecutionResult.success(f"Booked {summary}")

    @orca.plugin
    class SpoolmanForOrcaSlicer(orca.base):
        def register_capabilities(self):
            # threading: syncs run on background threads (without it, starting the startup timer
            # fails the load). tools: loading, renaming and deleting presets in the running app.
            try:
                orca.request_permissions(threading=True, tools=True)
            except TypeError:  # builds without the tools permission
                orca.request_permissions(threading=True)
            orca.register_capability(SyncAction)
            orca.register_capability(SettingsAction)
            if hasattr(orca, "pages"):
                orca.register_capability(SpoolmanTab)
            orca.register_capability(ActiveSpoolStep)
