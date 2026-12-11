"""The plugin's process-wide state, syncs and the settings window."""

from __future__ import annotations

import shutil
import threading
from html import escape
from pathlib import Path

from .config import BOOKING, DEFAULT_MACRO, DEFAULTS, LEGACY_KEYS, MODES, RESYNC_SECONDS
from .files import read_json, write_json
from .gcode import clean_macro
from .log import log
from .orca_host import can_drive_orca, message, notify, orca, run_command, system_catalog
from .pages import ICON_INLINE, LIVE_NOTE, SETTINGS_HTML
from .presets import preset_path
from .spoolman import Spoolman, SpoolmanError, normalize_url
from .sync import Report, Syncer, upgrade_state


class Plugin:
    """Process-wide state: storage, settings, one sync at a time, the re-sync thread."""

    storage: Path | None = None
    sync_lock = threading.Lock()
    resync_started = False
    stop = threading.Event()  # set when the plugin unloads (reload, disable, quitting)

    @classmethod
    def init(cls) -> None:
        if cls.storage is None:
            cls.storage = Path(orca.host.plugin.storage())
            cls.take_over_legacy_storage()

    @classmethod
    def take_over_legacy_storage(cls) -> None:
        """Copy settings and sync state from the plugin's earlier name, once."""
        if (cls.storage / "settings.json").exists():
            return
        for key in LEGACY_KEYS:
            old = cls.storage.parent / key
            if (old / "settings.json").exists():
                cls.storage.mkdir(parents=True, exist_ok=True)
                for name in ("settings.json", "state.json"):
                    if (old / name).exists():
                        shutil.copyfile(old / name, cls.storage / name)
                state = read_json(cls.storage / "state.json")
                if state is not None:
                    write_json(cls.storage / "state.json", upgrade_state(state))
                log(f"took over settings from {key}")
                return

    @classmethod
    def settings(cls) -> dict:
        saved = dict(read_json(cls.storage / "settings.json") or {}) if cls.storage else {}
        if "booking" not in saved and "set_active_spool" in saved:  # settings of 0.x / early 1.0
            saved["booking"] = "printer" if saved["set_active_spool"] else "off"
        saved.pop("set_active_spool", None)
        settings = {**DEFAULTS, **saved}
        if settings["booking"] not in BOOKING:
            settings["booking"] = DEFAULTS["booking"]
        return settings

    @classmethod
    def save_settings(cls, settings: dict) -> None:
        cls.storage.mkdir(parents=True, exist_ok=True)
        write_json(cls.storage / "settings.json", {**DEFAULTS, **settings})

    @classmethod
    def preset_folder(cls) -> Path:
        """The user filament preset folder OrcaSlicer reads (per signed-in user, or "default")."""
        bundle = orca.host.preset_bundle()
        for collection, sub in ((bundle.filaments, None), (bundle.printers, "filament"), (bundle.prints, "filament")):
            for name in collection.preset_names():
                preset = collection.find_preset(name)
                if preset is not None and preset.is_user() and preset.file:
                    folder = Path(preset.file).parent
                    return folder if sub is None else folder.parent / sub
        return cls.storage.parents[2] / "user" / "default" / "filament"  # <data>/orca_plugins/plugin_data/<key>

    @classmethod
    def syncer(cls) -> Syncer:
        settings = cls.settings()
        if not settings["spoolman_url"]:
            raise SpoolmanError("Set your Spoolman address in Spoolman Settings first.")
        return Syncer(
            Spoolman(settings["spoolman_url"]),
            system_catalog(),
            cls.preset_folder(),
            cls.storage / "state.json",
            per_spool=settings["profiles"] != "filament",
            delete_live=delete_in_orca,
            rename_live=rename_in_orca,
        )


def import_into_orca(name: str) -> None:
    # Import Configs reads a copy: importing the very file OrcaSlicer writes to would overwrite it
    # while reading.
    staging = Plugin.storage / "import"
    staging.mkdir(parents=True, exist_ok=True)
    source = preset_path(Plugin.preset_folder(), name)
    copy = staging / source.name
    copy.write_bytes(source.read_bytes())
    try:
        run_command("preset_import", {"path": str(copy), "on_conflict": "overwrite"})
    finally:
        copy.unlink(missing_ok=True)


def delete_in_orca(name: str) -> bool:
    if not can_drive_orca():
        return False
    try:
        run_command("preset_delete", {"type": "filament", "name": name})
        return True
    except Exception as exc:
        log(f"couldn't delete {name!r} now; it goes at the next start: {exc}")
        return False


def rename_in_orca(old: str, new: str) -> bool:
    if not can_drive_orca():
        return False
    try:
        import_into_orca(new)
    except Exception as exc:
        log(f"couldn't rename {old!r} to {new!r} now: {exc}")
        return False
    try:
        for row in (run_command("filament_list", {}) or {}).get("filaments", []):
            if str(row.get("preset") or "") == old and not row.get("mixed"):
                run_command(
                    "preset_select", {"type": "filament", "name": new, "filament_slot": int(row["filament_slot"])}
                )
    except Exception as exc:  # e.g. unsaved edits to the old preset: keep it for now
        log(f"couldn't move the slots from {old!r} to {new!r}: {exc}")
        delete_in_orca(new)
        return False
    delete_in_orca(old)
    return True


def load_into_orca(report: Report) -> None:
    """Load added and updated presets into the running OrcaSlicer; what fails loads at the next start."""
    if not can_drive_orca():
        return
    for name in report.created + report.updated:
        if name in report.loaded:
            continue
        try:
            import_into_orca(name)
            report.loaded.append(name)
        except Exception as exc:  # no tools permission, a dialog in the way...
            log(f"couldn't load {name!r} now; it loads at the next start: {exc}")


def sync_now(automatic: bool, live: bool) -> None:
    """One sync. `live`: running on a thread of a Script run, which may drive OrcaSlicer."""
    if not Plugin.sync_lock.acquire(blocking=False):
        return
    try:
        report = Plugin.syncer().sync(live=live and can_drive_orca())
        log(report.summary())
        load_into_orca(report)
        if report.needs_restart and not can_drive_orca():
            report.note = LIVE_NOTE
        # Renames (grams left) are routine; anything else is worth a message.
        if not automatic or report.created or report.updated or report.removed or report.errors:
            message(report.summary(), icon="warning" if report.errors else "info")
        if automatic and not live and report.stale:
            notify(
                f"Spoolman: {report.stale} spool(s) changed. Press Space and run Sync Spoolman "
                "to update the filament list."
            )
    except Exception as exc:
        log(f"sync failed: {exc}")
        if not automatic or not isinstance(exc, SpoolmanError):
            message(f"Sync failed:\n{exc}", icon="error")
    finally:
        Plugin.sync_lock.release()


def start_sync(automatic: bool, live: bool = False) -> None:
    threading.Thread(target=sync_now, args=(automatic, live), daemon=True).start()


def keep_syncing() -> None:
    """Re-sync every RESYNC_SECONDS until OrcaSlicer closes. Call from a Script run: only its threads
    may drive OrcaSlicer, which keeps spool names current and the slots on them."""
    if Plugin.resync_started:
        return
    Plugin.resync_started = True

    def loop():
        while not Plugin.stop.wait(RESYNC_SECONDS):
            try:
                if Plugin.settings()["spoolman_url"]:
                    sync_now(automatic=True, live=True)
            except Exception as exc:
                log(f"scheduled sync failed: {exc}")

    threading.Thread(target=loop, daemon=True).start()


def push_saved(name: str) -> None:
    with Plugin.sync_lock:
        try:
            report = Plugin.syncer().push_saved(name)
            if report.pushed:
                log("saved to Spoolman: " + "; ".join(report.pushed))
        except Exception as exc:
            log(f"saving {name!r} to Spoolman failed: {exc}")
            message(f"Couldn't save {name} to Spoolman:\n{exc}\n\nThe next sync tries again.", icon="warning")


def open_settings() -> None:
    settings = Plugin.settings()
    html = (
        SETTINGS_HTML.replace("__ICON__", ICON_INLINE)
        .replace("__URL__", escape(settings["spoolman_url"], quote=True))
        .replace("__STARTUP__", "checked" if settings["sync_on_startup"] else "")
        .replace("__SPOOL__", "selected" if settings["profiles"] != "filament" else "")
        .replace("__FILAMENT__", "selected" if settings["profiles"] == "filament" else "")
        .replace("__B_PRINTER__", "selected" if settings["booking"] == "printer" else "")
        .replace("__B_ESTIMATE__", "selected" if settings["booking"] == "estimate" else "")
        .replace("__B_OFF__", "selected" if settings["booking"] == "off" else "")
        .replace("__DEFAULT_MACRO__", escape(DEFAULT_MACRO, quote=True))
        .replace("__MACRO__", escape(settings["active_spool_macro"], quote=True))
        .replace("__NOTE__", "" if can_drive_orca() else f'<p class="hint">{escape(LIVE_NOTE)}</p>')
    )
    window = None

    def on_message(data):
        data = data if isinstance(data, dict) else {}
        url = normalize_url(str(data.get("url", "")))
        if data.get("action") == "test":

            def test():
                try:
                    spools = Spoolman(url).spools()
                    window.post({"action": "status", "ok": True, "text": f"Connected: {len(spools)} active spool(s)."})
                except Exception as exc:
                    window.post({"action": "status", "ok": False, "text": str(exc)})

            threading.Thread(target=test, daemon=True).start()
        elif data.get("action") == "save":
            if not url:
                window.post({"action": "status", "ok": False, "text": "Enter your Spoolman address."})
                return
            mode = str(data.get("profiles"))
            Plugin.save_settings(
                {
                    "spoolman_url": url,
                    "profiles": mode if mode in MODES else "spool",
                    "sync_on_startup": bool(data.get("sync_on_startup")),
                    "booking": str(data.get("booking")) if data.get("booking") in BOOKING else "printer",
                    "active_spool_macro": clean_macro(str(data.get("active_spool_macro", ""))),
                }
            )
            window.close()
            start_sync(automatic=False)

    window = orca.host.ui.create_window(
        html=html, title="Spoolman Settings", width=600, height=740 if can_drive_orca() else 790, on_message=on_message
    )
