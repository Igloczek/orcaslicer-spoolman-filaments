"""Building presets and reading and writing their files."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from .catalog import Catalog, closest_system_profile
from .config import EXTRA_PREFIX, ID_PREFIX, NOT_COPIED, OURS, PERCENTS, PLATE_TEMPS, SYNCED
from .files import read_json, write_json
from .naming import material_of, vendor_of, without_plus
from .spoolman import SpoolmanError
from .values import as_setting, canonical, decode_extra


def build_preset(catalog: Catalog, filament: dict, name: str, filament_id: str, version: str) -> tuple[dict, str]:
    """The preset for a filament, and the system profile it started from.

    Lowest to highest precedence: the closest system profile (copied, not inherited: OrcaSlicer
    keeps a preset's own filament_id only when it has no parent), Spoolman's own filament fields,
    then the orca_<setting> extra fields.
    """
    material = material_of(filament)
    parent = closest_system_profile(catalog, filament, material)
    if parent is None and without_plus(material) != material:
        material = without_plus(material)
        parent = closest_system_profile(catalog, filament, material)
    if parent is None:
        raise SpoolmanError(f"No OrcaSlicer system profile for material {material!r} ({filament.get('name')})")
    preset: dict[str, Any] = {
        k: v for k, v in catalog.config_of(parent).items() if k not in NOT_COPIED and v is not None
    }

    def put(key: str, value: Any) -> None:
        if value is not None and value != "":
            preset[key] = [as_setting(value)]

    put("filament_type", material)
    put("filament_vendor", vendor_of(filament) or None)
    if filament.get("color_hex"):
        put("default_filament_colour", "#" + filament["color_hex"][:6].upper())
    put("filament_density", filament.get("density"))
    put("filament_diameter", filament.get("diameter"))
    if filament.get("price") and filament.get("weight"):
        put("filament_cost", round(filament["price"] / filament["weight"] * 1000, 2))
    if filament.get("settings_extruder_temp"):
        put("nozzle_temperature", filament["settings_extruder_temp"])
        put("nozzle_temperature_initial_layer", filament["settings_extruder_temp"])
    if filament.get("settings_bed_temp"):
        for key in PLATE_TEMPS:
            put(key, filament["settings_bed_temp"])
    for field_key, raw in (filament.get("extra") or {}).items():
        setting = field_key[len(EXTRA_PREFIX) :]
        if not field_key.startswith(EXTRA_PREFIX) or setting not in SYNCED:
            continue
        value = decode_extra(raw)
        if value is None:
            continue
        if isinstance(value, list):
            if any(str(v).strip('"') for v in value):
                preset[setting] = [str(v) for v in value]
        elif not (isinstance(value, str) and value.strip('"') == ""):
            put(setting, f"{as_setting(value)}%" if setting in PERCENTS else value)
    preset.update(
        {
            "name": name,
            "inherits": "",
            "from": "User",
            "version": version,
            "filament_id": filament_id,
            "filament_settings_id": [name],
            "compatible_printers": [],
            "compatible_printers_condition": "",
        }
    )
    return preset, parent


def edits_in(saved: dict | None, last_built: dict | None) -> list[str]:
    """Keys of the preset changed in OrcaSlicer since the plugin last wrote it."""
    if not saved or not last_built:
        return []
    return [
        key
        for key, value in saved.items()
        if key not in OURS and key in last_built and canonical(value) != canonical(last_built[key])
    ]


def merge(built: dict, saved: dict | None, edits: list[str]) -> dict:
    """The built preset plus the edits made in OrcaSlicer and the keys OrcaSlicer added on saving."""
    merged = dict(built)
    for key, value in (saved or {}).items():
        if key not in OURS and (key in edits or key not in merged):
            merged[key] = value
    return merged


def read_info(path: Path) -> dict[str, str]:
    """An OrcaSlicer .info file (its Orca Cloud bookkeeping) as a dict."""
    info = {}
    try:
        for line in path.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep:
                info[key.strip()] = value.strip()
    except OSError:
        pass
    return info


def write_info(path: Path, info: dict[str, str]) -> None:
    path.write_text(
        "".join(f"{k} = {info.get(k, '')}\n" for k in ("sync_info", "user_id", "setting_id", "base_id", "updated_time"))
    )


# OrcaSlicer keeps a user preset without a parent (every preset of this plugin) in this subfolder of
# the user filament folder, and loads it first: a file of the same name in the folder itself is
# never loaded.
BASE_FOLDER = "base"


def preset_path(folder: Path, name: str) -> Path:
    """The file of a preset in the user filament folder, refusing any name that would land elsewhere."""
    base = folder / BASE_FOLDER
    path = base / f"{name}.json"
    if path.resolve().parent != base.resolve():
        raise SpoolmanError(f"Refusing unsafe preset name {name!r}")
    return path


def written_by_us(path: Path) -> bool:
    """True for a missing file or one this plugin wrote; never a preset the user made."""
    if not path.exists():
        return True
    data = read_json(path)
    return isinstance(data, dict) and str(data.get("filament_id", "")).startswith(ID_PREFIX)


def is_ours(path: Path) -> bool:
    """True when the plugin may write or remove this preset: no preset of the user's has its name,
    neither in base/ nor in the folder root (OrcaSlicer would load one instead of the other)."""
    root_copy = path.parent.parent / path.name if path.parent.name == BASE_FOLDER else path
    return written_by_us(path) and written_by_us(root_copy)


def move_preset(source: Path, target: Path) -> None:
    """Move a preset file and its .info."""
    target.parent.mkdir(parents=True, exist_ok=True)
    source.replace(target)
    if source.with_suffix(".info").exists():
        source.with_suffix(".info").replace(target.with_suffix(".info"))


def adopt_stray_presets(folder: Path) -> list[str]:
    """Move the presets earlier versions wrote to the folder root into base/, where OrcaSlicer looks.

    Where both copies exist, OrcaSlicer loaded the one in base/. The newer copy stays: a newer root
    copy is the plugin's last update, which never reached OrcaSlicer; a newer base/ copy was saved in
    OrcaSlicer, and the sync takes its edits as usual. Returns the names of the presets whose base/
    copy was replaced: OrcaSlicer has to load them again."""
    replaced = []
    for stray in sorted(folder.glob("*.json")):
        data = read_json(stray)
        if not (isinstance(data, dict) and str(data.get("filament_id", "")).startswith(ID_PREFIX)):
            continue  # the user's own preset
        target = folder / BASE_FOLDER / stray.name
        if not target.exists():
            move_preset(stray, target)  # the copy OrcaSlicer loaded: nothing changes for it
        elif not written_by_us(target):
            continue  # a preset of the user's has this name in base/: leave both alone
        elif stray.stat().st_mtime > target.stat().st_mtime:
            save_preset(target, data)  # marks a cloud copy for upload
            stray.unlink()
            replaced.append(stray.stem)
        else:
            stray.unlink()
    return replaced


def remove_preset(path: Path) -> None:
    """Delete a preset file. One in the Orca Cloud keeps its .info, marked for deletion, so OrcaSlicer
    deletes the cloud copy on its next start instead of downloading it again."""
    path.unlink(missing_ok=True)
    info_path = path.with_suffix(".info")
    info = read_info(info_path)
    if info.get("setting_id"):
        write_info(info_path, {**info, "sync_info": "delete"})
    else:
        info_path.unlink(missing_ok=True)


def save_preset(path: Path, preset: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, preset)
    info_path = path.with_suffix(".info")
    info = read_info(info_path)
    if info.get("setting_id"):
        # In the Orca Cloud already: mark this version for upload, or the cloud copy wins.
        write_info(info_path, {**info, "sync_info": "update", "updated_time": str(int(time.time()))})
    else:
        # No .info: OrcaSlicer uploads it as new. A setting_id without sync_info would look
        # uploaded already, and the cloud sync would delete it as removed elsewhere.
        info_path.unlink(missing_ok=True)


def filament_folder(preset_file: str, sub: str | None) -> Path:
    """The user filament folder, from the file of any user preset: a filament one (sub None), or a
    printer or process one (sub "filament"). Presets without a parent are in a base/ subfolder."""
    folder = Path(preset_file).parent
    if folder.name == "base":
        folder = folder.parent
    return folder if sub is None else folder.parent / sub
