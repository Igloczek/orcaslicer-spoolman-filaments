# /// script
# dependencies = []
# [tool.orcaslicer.plugin]
# name = "Spoolman for OrcaSlicer"
# description = "Your Spoolman spools in OrcaSlicer's filament list, with grams left, settings synced both ways, and prints booked to the right spool"
# author = "Bartek Igielski"
# version = "0.1.0"
# ///

"""Spoolman for OrcaSlicer.

Every active Spoolman spool becomes an OrcaSlicer filament preset named after
the spool and the filament left ("JAYO PLA+ Black · 550 g"), so the
sidebar's own filament list is the spool picker. Presets start from the
closest OrcaSlicer system profile, take Spoolman's data and "orca_<setting>"
extra fields, and write settings edited in OrcaSlicer back to Spoolman.
Sliced G-code names the spool (SET_ACTIVE_SPOOL), so Moonraker books the
filament used to it. A "Spoolman" tab shows Spoolman's own web UI.

The sections up to "OrcaSlicer" are plain Python, tested in tests/ without
OrcaSlicer. https://github.com/Igloczek/spoolman-for-orcaslicer
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import re
import shutil
import threading
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from typing import Any

try:
    import orca
except ImportError:  # tests and tooling import everything but the OrcaSlicer part
    orca = None

PLUGIN_NAME = "Spoolman for OrcaSlicer"
# Storage folder of this plugin's earlier name; its settings and sync state are taken over once.
LEGACY_KEYS = ("spoolman_filaments",)

# Presets carry filament_id SPOOLMAN_S<spool> (per spool) or SPOOLMAN_<filament> (per filament).
ID_PREFIX = "SPOOLMAN_"
# Spoolman extra fields holding OrcaSlicer settings. The keys match PipSpool's, so data it stored
# in Spoolman carries over.
EXTRA_PREFIX = "orca_"
# Filaments with the same value in this Spoolman field share their settings.
SHARE_FIELD = "orca_profile"

GRAM_STEP = 50  # per-spool names round the filament left to this, so they change rarely
RESYNC_SECONDS = 300  # after a sync the user starts, re-sync this often until OrcaSlicer closes
DEFAULT_MACRO = "SET_ACTIVE_SPOOL ID={id}"
MODES = ("spool", "filament")
# How a print's filament is booked to its spools: the printer measures it (Klipper/Moonraker, via the
# active-spool command in the G-code), the slicer's estimate is booked on export, or not at all.
BOOKING = ("printer", "estimate", "off")
BOOKED_DAYS = 7  # the same G-code exported again within this many days isn't booked twice
DEFAULTS = {
    "spoolman_url": "",
    "profiles": "spool",
    "sync_on_startup": True,
    "booking": "printer",
    "active_spool_macro": DEFAULT_MACRO,
}

# The settings that get a Spoolman extra field and sync both ways: key -> (label, type, unit).
# Only these are ever read from Spoolman, so whoever can edit Spoolman can't, say, put start
# G-code into every print.
SYNCED: dict[str, tuple[str, str, str | None]] = {
    "filament_flow_ratio": ("Flow ratio", "float", None),
    "filament_max_volumetric_speed": ("Max volumetric speed", "float", "mm³/s"),
    "enable_pressure_advance": ("Enable pressure advance", "boolean", None),
    "pressure_advance": ("Pressure advance", "float", None),
    "nozzle_temperature": ("Nozzle temperature", "integer", "°C"),
    "nozzle_temperature_initial_layer": ("Nozzle temperature, first layer", "integer", "°C"),
    "hot_plate_temp": ("Smooth PEI plate temperature", "integer", "°C"),
    "hot_plate_temp_initial_layer": ("Smooth PEI plate temperature, first layer", "integer", "°C"),
    "textured_plate_temp": ("Textured PEI plate temperature", "integer", "°C"),
    "textured_plate_temp_initial_layer": ("Textured PEI plate temperature, first layer", "integer", "°C"),
    "cool_plate_temp": ("Cool plate temperature", "integer", "°C"),
    "cool_plate_temp_initial_layer": ("Cool plate temperature, first layer", "integer", "°C"),
    "textured_cool_plate_temp": ("Textured cool plate temperature", "integer", "°C"),
    "textured_cool_plate_temp_initial_layer": ("Textured cool plate temperature, first layer", "integer", "°C"),
    "eng_plate_temp": ("Engineering plate temperature", "integer", "°C"),
    "eng_plate_temp_initial_layer": ("Engineering plate temperature, first layer", "integer", "°C"),
    "supertack_plate_temp": ("SuperTack plate temperature", "integer", "°C"),
    "supertack_plate_temp_initial_layer": ("SuperTack plate temperature, first layer", "integer", "°C"),
    "filament_retraction_length": ("Retraction length", "float", "mm"),
    "filament_retraction_speed": ("Retraction speed", "float", "mm/s"),
    "filament_deretraction_speed": ("Deretraction speed", "float", "mm/s"),
    "filament_retraction_minimum_travel": ("Retraction travel distance threshold", "float", "mm"),
    "filament_retract_when_changing_layer": ("Retract on layer change", "boolean", None),
    "filament_retract_restart_extra": ("Extra length on restart", "float", "mm"),
    "filament_wipe": ("Wipe while retracting", "boolean", None),
    "filament_wipe_distance": ("Wipe distance", "float", "mm"),
    "filament_retract_before_wipe": ("Retract amount before wipe", "float", "%"),
    "filament_z_hop": ("Z-hop height", "float", "mm"),
    "filament_z_hop_types": ("Z-hop type", "choice", None),
    "filament_retract_lift_above": ("Only lift Z above", "float", "mm"),
    "filament_retract_lift_below": ("Only lift Z below", "float", "mm"),
    "filament_retract_lift_enforce": ("Z-hop on surfaces", "choice", None),
    "fan_min_speed": ("Fan min speed", "integer", "%"),
    "fan_max_speed": ("Fan max speed", "integer", "%"),
    "filament_density": ("Density", "float", "g/cm³"),
    "filament_diameter": ("Diameter", "float", "mm"),
    "filament_cost": ("Cost", "float", "per kg"),
    "filament_notes": ("Notes", "text", None),
}
# The values a "choice" field offers: OrcaSlicer's own, as its preset files write them.
CHOICES = {
    "filament_z_hop_types": ["Auto Lift", "Normal Lift", "Slope Lift", "Spiral Lift"],
    "filament_retract_lift_enforce": ["All Surfaces", "Top Only", "Bottom Only", "Top and Bottom"],
}
# Settings OrcaSlicer writes as a percentage ("70%"); Spoolman keeps the number.
PERCENTS = {"filament_retract_before_wipe"}
PLATE_TEMPS = [k for k in SYNCED if k.endswith(("plate_temp", "plate_temp_initial_layer"))]

# Keys of a system profile that describe that profile, not the filament.
NOT_COPIED = {
    "inherits",
    "compatible_printers",
    "compatible_printers_condition",
    "compatible_prints",
    "compatible_prints_condition",
    "filament_settings_id",
    "filament_id",
    "setting_id",
    "name",
    "from",
    "instantiation",
    "description",
    "version",
    "renamed_from",
}
# Keys the plugin always sets; a different value in the file is never an edit made in OrcaSlicer.
OURS = {
    "name",
    "inherits",
    "from",
    "version",
    "filament_id",
    "filament_settings_id",
    "compatible_printers",
    "compatible_printers_condition",
}


def log(message: str) -> None:
    print(f"[{PLUGIN_NAME}] {message}", flush=True)


class SpoolmanError(RuntimeError):
    pass


# --- Spoolman ------------------------------------------------------------------------------------


def normalize_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    return url if not url or "://" in url else "http://" + url


def redact_url(url: str) -> str:
    """The URL without user:password, for messages and logs."""
    parts = urllib.parse.urlsplit(url)
    if parts.username is None and parts.password is None:
        return url
    netloc = f"{parts.hostname or ''}:{parts.port}" if parts.port else parts.hostname or ""
    return urllib.parse.urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


class Spoolman:
    """The bits of Spoolman's REST API the plugin uses."""

    def __init__(self, url: str, timeout: float = 10):
        self.url = normalize_url(url)
        self.shown_url = redact_url(self.url)
        self.timeout = timeout

    def request(self, method: str, path: str, body: Any = None) -> Any:
        parts = urllib.parse.urlsplit(self.url + path)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise SpoolmanError(f"Not an http(s) address: {self.shown_url}")
        # HTTPSConnection checks the certificate against the system's CAs.
        connection = (http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection)(
            parts.hostname, parts.port, timeout=self.timeout
        )
        headers = {"Accept": "application/json"}
        if parts.username is not None:  # https://user:pass@host -> HTTP Basic auth
            login = f"{urllib.parse.unquote(parts.username)}:{urllib.parse.unquote(parts.password or '')}"
            headers["Authorization"] = "Basic " + base64.b64encode(login.encode()).decode()
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        try:
            connection.request(
                method, urllib.parse.urlunsplit(("", "", parts.path, parts.query, "")), body=data, headers=headers
            )
            response = connection.getresponse()
            payload = response.read()
        except OSError as exc:
            raise SpoolmanError(f"Cannot reach Spoolman at {self.shown_url}: {exc}") from exc
        finally:
            connection.close()
        if response.status >= 400:
            raise SpoolmanError(f"Spoolman {method} {path}: HTTP {response.status}")
        try:
            return json.loads(payload) if payload else None
        except ValueError as exc:
            raise SpoolmanError(
                f"Spoolman {method} {path} didn't answer with JSON; is {self.shown_url} Spoolman's address?"
            ) from exc

    def spools(self) -> list[dict]:
        """Every spool that isn't archived, with its filament."""
        return [
            s
            for s in self.request("GET", "/api/v1/spool?allow_archived=false") or []
            if isinstance(s, dict) and not s.get("archived")
        ]

    def fields(self) -> dict[str, dict]:
        return {f["key"]: f for f in self.request("GET", "/api/v1/field/filament") or []}

    def add_missing_fields(self, existing: dict[str, dict]) -> list[str]:
        """Create the extra fields the plugin uses that Spoolman doesn't have yet."""
        added, order = [], 100 + len(existing)
        wanted = [
            (
                EXTRA_PREFIX + key,
                {
                    "name": f"Orca: {label}",
                    "field_type": kind,
                    **({"unit": unit} if unit and kind in ("integer", "float") else {}),
                    **({"choices": CHOICES[key], "multi_choice": False} if kind == "choice" else {}),
                },
            )
            for key, (label, kind, unit) in SYNCED.items()
        ]
        wanted.append(
            (
                SHARE_FIELD,
                {"name": "Orca: Profile (filaments with the same value share settings)", "field_type": "text"},
            )
        )
        for key, definition in wanted:
            if key not in existing:
                self.request("POST", f"/api/v1/field/filament/{key}", {**definition, "order": order})
                added.append(key)
                order += 1
        return added

    def use(self, spool_id: int, grams: float) -> None:
        """Book filament used to a spool."""
        self.request("PUT", f"/api/v1/spool/{int(spool_id)}/use", {"use_weight": round(float(grams), 2)})

    def set_filament_extra(self, filament_id: int, extra: dict[str, str | None]) -> None:
        """Set extra fields of a filament; None clears one. The others are kept.

        Spoolman up to 0.23 replaces a filament's whole `extra` on PATCH, so the patch carries
        every field: the current ones with these changes applied.
        """
        path = f"/api/v1/filament/{int(filament_id)}"
        current = dict((self.request("GET", path) or {}).get("extra") or {})
        for key, value in extra.items():
            if value is None:
                current.pop(key, None)
            else:
                current[key] = value
        self.request("PATCH", path, {"extra": current})


# --- Values --------------------------------------------------------------------------------------


def decode_extra(value: Any) -> Any:
    """Spoolman extra values are JSON, sometimes encoded more than once."""
    for _ in range(3):
        if not isinstance(value, str):
            break
        try:
            value = json.loads(value)
        except ValueError:
            break
    return value


def canonical(value: Any) -> Any:
    """A profile value in one form, whatever its JSON shape (["250"], "250", 250, '"text"')."""
    if isinstance(value, list):
        if len(value) != 1:
            return [canonical(v) for v in value]
        value = value[0]
    if not isinstance(value, str):
        return value
    text, stripped = value, value.strip()
    if len(stripped) >= 2 and stripped[0] == stripped[-1] == '"':
        try:
            text = json.loads(stripped)
        except ValueError:
            text = stripped[1:-1]
    try:
        number = float(text.strip())
        return int(number) if number.is_integer() else number
    except (TypeError, ValueError):
        return text


def encode_extra(field_def: dict, value: Any) -> str | None:
    """A profile value as a Spoolman extra field of that field's type; None when it doesn't fit."""
    kind = field_def.get("field_type")
    if isinstance(value, list) and kind == "text" and len(value) != 1:
        return json.dumps(json.dumps(value, separators=(",", ":")))
    value = canonical(value)
    if isinstance(value, str) and value.strip().endswith("%") and kind in ("integer", "float"):
        value = canonical(value.strip()[:-1])
    if value in (None, "", "nil"):
        return None
    try:
        if kind == "integer":
            value = int(float(value))
        elif kind == "float":
            value = float(value)
        elif kind == "boolean":
            value = str(value).strip().lower() in ("1", "1.0", "true", "yes", "on")
        elif kind == "choice":
            if str(value) not in (field_def.get("choices") or []):
                return None
            value = str(value)
        else:
            value = str(value)
    except (TypeError, ValueError):
        return None
    return json.dumps(value)


def as_setting(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def first_value(serialized: str | None) -> str:
    """First element of an OrcaSlicer serialized option ('"PLA";"PETG"', 'PLA', '1.2,1.3')."""
    text = (serialized or "").strip()
    if text.startswith('"'):
        match = re.match(r'"((?:[^"\\]|\\.)*)"', text)
        if match:
            return match.group(1).replace('\\"', '"').replace("\\\\", "\\")
    return re.split(r"[;,]", text, maxsplit=1)[0].strip()


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9+]+", (text or "").lower())


def material_of(filament: dict) -> str:
    """'Flexible (TPU)' -> 'TPU': Spoolman materials often carry the base type in parentheses."""
    material = filament.get("material") or ""
    match = re.search(r"\(([^)]+)\)", material)
    return (match.group(1) if match else material).strip()


def without_plus(material: str) -> str:
    """'PLA+' / 'PETG Plus' -> 'PLA' / 'PETG': OrcaSlicer files "plus" filaments under the base type."""
    return re.sub(r"\s*(\+|\bplus)$", "", material, flags=re.IGNORECASE).strip() or material


def vendor_of(filament: dict) -> str:
    return str((filament.get("vendor") or {}).get("name") or "")


def safe_name(name: str) -> str:
    # '@' would tie the preset to the printer named after it. The name is the file name too: no
    # path separators, characters Windows reserves, or control characters.
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f@]', " ", str(name))
    return " ".join(name.split()).strip(" .")[:80]


# --- Presets -------------------------------------------------------------------------------------


@dataclass
class SystemFilament:
    name: str
    vendor: str
    material: str
    compatible: bool  # with the printer selected in OrcaSlicer


@dataclass
class Catalog:
    """OrcaSlicer's system filament profiles, which presets are built from."""

    filaments: list[SystemFilament]
    config_of: Callable[[str], dict[str, str]]

    def names(self) -> set[str]:
        return {f.name for f in self.filaments}


def closest_system_profile(catalog: Catalog, filament: dict, material: str) -> str | None:
    """Same material, the filament's vendor if OrcaSlicer has it (else Generic), sharing the name's
    modifiers ("Matte", "PRO", "Silk"...), preferably tuned for the current printer."""
    vendor = vendor_of(filament).lower()
    hints = set(words(filament.get("name", ""))) - set(words(vendor)) - set(words(material))
    best, best_rank = None, None
    for candidate in catalog.filaments:
        if candidate.material.upper() != material.upper():
            continue
        if vendor and candidate.vendor.lower() == vendor:
            score = 10
        elif candidate.vendor.lower() == "generic":
            score = 0
        else:
            continue
        modifiers = set(words(candidate.name.split(" @")[0])) - set(words(candidate.vendor)) - set(words(material))
        score += 3 * len(modifiers & hints) - 3 * len(modifiers - hints)
        score += 2 if candidate.compatible else -5
        # On a tie the printer's own variant ("@Elegoo Centauri") beats the portable "@System".
        rank = (score, not candidate.name.endswith("@System"), candidate.name)
        if best_rank is None or rank > best_rank:
            best, best_rank = candidate.name, rank
    return best


def shared_label(filament: dict) -> str:
    value = decode_extra((filament.get("extra") or {}).get(SHARE_FIELD))
    return safe_name(value) if isinstance(value, str) else ""


def share_key(filament: dict) -> str:
    label = shared_label(filament)
    return f"profile:{label.lower()}" if label else str(int(filament["id"]))


def share_groups(filaments: dict[int, dict]) -> dict[str, list[dict]]:
    """Filaments by the settings they share; each list starts with its lowest id, which leads."""
    groups: dict[str, list[dict]] = {}
    for fid in sorted(filaments):
        groups.setdefault(share_key(filaments[fid]), []).append(filaments[fid])
    return groups


def spool_preset_name(spool: dict) -> str:
    """'<vendor> <material> <name> · <grams left> g', e.g. 'JAYO PLA+ Black · 550 g'."""
    filament = spool.get("filament") or {}
    vendor, material, name = vendor_of(filament), str(filament.get("material") or ""), str(filament.get("name") or "")
    parts = [] if vendor and name.lower().startswith(vendor.lower()) else [vendor]
    if material and material.lower() not in name.lower():
        parts.append(material)
    label = safe_name(" ".join([*parts, name])) or "Spool"
    grams = spool.get("remaining_weight")
    if isinstance(grams, (int, float)):
        label += f" · {max(0, round(grams / GRAM_STEP) * GRAM_STEP)} g"
    return label


def filament_preset_name(group: list[dict]) -> str:
    """The Orca: Profile value for shared settings, else '<vendor> <name>'."""
    label = shared_label(group[0])
    if label:
        return safe_name(label) or "Filament"
    filament = group[0]
    vendor, name = vendor_of(filament), filament.get("name") or f"Filament {filament['id']}"
    if vendor and not name.lower().startswith(vendor.lower()):
        name = f"{vendor} {name}"
    return safe_name(name) or "Filament"


def unique_names(targets: list[Target], taken: set[str] = frozenset()) -> list[Target]:
    """OrcaSlicer knows presets by name only. Names that two presets would share (two spools of one
    filament with the same grams left), or that a system preset already has (`taken`), get the
    Spoolman id: 'JAYO PLA+ Grey #19 · 1100 g'."""
    count: dict[str, int] = {}
    for target in targets:
        count[target.name.lower()] = count.get(target.name.lower(), 0) + 1
    taken_lower = {t.lower() for t in taken}
    for target in targets:
        if count[target.name.lower()] > 1 or target.name.lower() in taken_lower:
            tag = "#" + target.filament_id[len(ID_PREFIX) :].lstrip("S")
            target.name = (
                target.name.replace(" · ", f" {tag} · ", 1) if " · " in target.name else f"{target.name} {tag}"
            )
    return targets


@dataclass
class Target:
    """A preset the sync keeps: its state key, name and id, the filament it's built from, and the
    filaments its edits go to."""

    key: str
    name: str
    filament_id: str
    filament: dict
    shares_with: list[int]


def targets_for(spools: list[dict], per_spool: bool, taken: set[str] = frozenset()) -> list[Target]:
    return unique_names(_targets(spools, per_spool), taken)


def _targets(spools: list[dict], per_spool: bool) -> list[Target]:
    filaments: dict[int, dict] = {}
    for spool in spools:
        filament = spool.get("filament") or {}
        if not spool.get("archived") and "id" in filament:
            filaments.setdefault(int(filament["id"]), filament)
    groups = share_groups(filaments)
    if not per_spool:
        return [
            Target(
                key,
                filament_preset_name(group),
                f"{ID_PREFIX}{int(group[0]['id'])}",
                group[0],
                [int(f["id"]) for f in group],
            )
            for key, group in groups.items()
        ]
    targets = []
    for spool in sorted(spools, key=lambda s: int(s.get("id", 0))):
        filament = spool.get("filament") or {}
        if spool.get("archived") or "id" not in filament:
            continue
        # Built from the spool's own filament (its colour, temperatures).
        targets.append(
            Target(
                f"spool:{int(spool['id'])}",
                spool_preset_name(spool),
                f"{ID_PREFIX}S{int(spool['id'])}",
                filament,
                [int(f["id"]) for f in groups[share_key(filament)]],
            )
        )
    return targets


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


# --- Files ---------------------------------------------------------------------------------------


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def write_json(path: Path, data: Any) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=4, ensure_ascii=False) + "\n")
    tmp.replace(path)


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


def preset_path(folder: Path, name: str) -> Path:
    """The file of a preset, refusing any name that would land outside the folder."""
    path = folder / f"{name}.json"
    if path.resolve().parent != folder.resolve():
        raise SpoolmanError(f"Refusing unsafe preset name {name!r}")
    return path


def is_ours(path: Path) -> bool:
    """True for a missing file or one this plugin wrote; never a preset the user made."""
    if not path.exists():
        return True
    data = read_json(path)
    return isinstance(data, dict) and str(data.get("filament_id", "")).startswith(ID_PREFIX)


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


# --- Sync ----------------------------------------------------------------------------------------


@dataclass
class Report:
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    renamed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    pushed: list[str] = field(default_factory=list)
    fields_added: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    loaded: list[str] = field(default_factory=list)  # applied to the running OrcaSlicer already
    stale: int = 0  # presets whose name changed in Spoolman but that couldn't be renamed now
    note: str = ""

    @property
    def changed(self) -> bool:
        return bool(self.created or self.updated or self.renamed or self.removed)

    @property
    def needs_restart(self) -> bool:
        return any(n not in self.loaded for n in self.created + self.updated + self.removed)

    def summary(self) -> str:
        sections = [
            f"{label}:\n  " + "\n  ".join(items)
            for label, items in (
                ("Added", self.created),
                ("Updated", self.updated),
                ("Renamed", self.renamed),
                ("Removed", self.removed),
                ("Saved to Spoolman", self.pushed),
                ("New Spoolman fields", self.fields_added),
                ("Errors", self.errors),
            )
            if items
        ]
        if not sections:
            return "Your Spoolman presets are up to date."
        if self.needs_restart:
            sections.append("Restart OrcaSlicer to load the changes." + (f"\n{self.note}" if self.note else ""))
        return "\n\n".join(sections)


class Syncer:
    """Spoolman <-> preset files. Knows nothing of OrcaSlicer itself, so it is tested on its own.

    `delete_live(name)` deletes a preset from the running OrcaSlicer, and `rename_live(old, new)`
    loads preset `new`, moves the filament slots holding `old` to it and deletes `old`; each returns
    False when it can't.
    """

    def __init__(
        self,
        spoolman: Spoolman,
        catalog: Catalog,
        folder: Path,
        state_path: Path,
        per_spool: bool = True,
        version: str = "2.5.0.0",
        delete_live: Callable[[str], bool] | None = None,
        rename_live: Callable[[str, str], bool] | None = None,
    ):
        self.spoolman, self.catalog, self.folder, self.state_path = spoolman, catalog, folder, state_path
        self.per_spool, self.version = per_spool, version
        self.delete_live, self.rename_live = delete_live, rename_live

    def state(self) -> dict:
        return read_json(self.state_path) or {}

    def save_state(self, state: dict) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        write_json(self.state_path, state)

    def push(
        self, fids: list[int], saved: dict, edits: list[str], fields: dict[str, dict], report: Report
    ) -> dict[str, str]:
        """Write edited settings to the Spoolman filaments sharing them; returns the extra written."""
        extra = {}
        for key in edits:
            definition = fields.get(EXTRA_PREFIX + key) if key in SYNCED else None
            if not definition:
                continue
            if canonical(saved[key]) in (None, "", "nil"):
                extra[EXTRA_PREFIX + key] = None  # back to no override: the printer's value applies
                continue
            encoded = encode_extra(definition, saved[key])
            if encoded is not None:
                extra[EXTRA_PREFIX + key] = encoded
        if extra:
            for fid in fids:
                self.spoolman.set_filament_extra(fid, extra)
            report.pushed.append(f"{saved.get('name', fids[0])}: " + ", ".join(k[len(EXTRA_PREFIX) :] for k in extra))
        return extra

    def sync(self, live: bool = False) -> Report:
        """Bring the preset files in line with Spoolman.

        `live`: the running OrcaSlicer can follow a rename (rename_live), so presets whose name
        changed (grams left, a renamed filament) get the new name. Otherwise they keep the old one:
        a renamed file would leave its filament slots empty after the next start.
        """
        report = Report()
        state = self.state()
        spools = self.spoolman.spools()
        fields = self.spoolman.fields()
        report.fields_added = self.spoolman.add_missing_fields(fields)
        if report.fields_added:
            fields = self.spoolman.fields()
        self.folder.mkdir(parents=True, exist_ok=True)
        targets = targets_for(spools, self.per_spool, self.catalog.names())

        # Edits saved in OrcaSlicer go to Spoolman first, so every preset sharing those settings
        # (other spools, other filaments with the same Orca: Profile) is built with them below.
        pushed: dict[int, dict] = {}
        found: dict[str, tuple[dict | None, list[str]]] = {}
        for target in targets:
            known = state.get(target.key, {})
            if not known.get("name") or known.get("removed"):
                continue
            try:
                path = preset_path(self.folder, known["name"])
            except SpoolmanError:
                continue
            if not is_ours(path):
                continue
            saved = read_json(path)
            edits = edits_in(saved, known.get("built"))
            found[target.key] = (saved, edits)
            if edits:
                extra = self.push(target.shares_with, saved, edits, fields, report)
                for fid in target.shares_with:
                    pushed.setdefault(fid, {}).update(extra)

        new_state: dict[str, dict] = {}
        for target in targets:
            known = state.get(target.key, {})
            old_name = None if known.get("removed") else known.get("name")
            filament = target.filament
            filament = dict(filament, extra={**(filament.get("extra") or {}), **pushed.get(int(filament["id"]), {})})

            def build(
                name: str, saved: dict | None, edits: list[str], filament: dict = filament, target: Target = target
            ) -> tuple[dict, str, dict]:
                built, parent = build_preset(self.catalog, filament, name, target.filament_id, self.version)
                return built, parent, merge(built, saved, edits)

            try:
                name = target.name
                path = preset_path(self.folder, name)
                old_path = preset_path(self.folder, old_name) if old_name else path
                rename = old_path != path and old_path.exists()
                if rename and not (live and self.rename_live):
                    name, path, rename = old_name, old_path, False
                    report.stale += 1
                for checked in {path, old_path}:
                    if not is_ours(checked):
                        raise SpoolmanError(
                            f"{checked.name} is a preset of yours, not a Spoolman one; "
                            "rename it to let the plugin manage this spool"
                        )
                saved, edits = found.get(target.key) or (read_json(old_path), [])
                built, parent, preset = build(name, saved, edits)
            except SpoolmanError as exc:
                report.errors.append(str(exc))
                if known:
                    new_state[target.key] = known
                continue

            if rename:
                save_preset(path, preset)  # a new preset, and a new Orca Cloud copy
                if self.rename_live(old_name, name):
                    remove_preset(old_path)  # usually gone already with OrcaSlicer's delete
                    report.renamed.append(f"{old_name} → {name}")
                    report.loaded.append(name)
                    new_state[target.key] = {
                        "name": name,
                        "parent": parent,
                        "built": built,
                        "shares_with": target.shares_with,
                    }
                    continue
                path.unlink(missing_ok=True)
                report.stale += 1
                name, path = old_name, old_path
                built, parent, preset = build(name, saved, edits)

            new_state[target.key] = {"name": name, "parent": parent, "built": built, "shares_with": target.shares_with}
            if saved == preset and old_path == path:
                continue
            if old_path != path:
                old_path.unlink(missing_ok=True)
            save_preset(path, preset)
            (report.updated if saved else report.created).append(name)

        in_use = {entry["name"] for entry in new_state.values()}
        for key, known in state.items():
            if key in new_state or known.get("name") in in_use:
                continue
            try:
                path = preset_path(self.folder, known["name"])
            except (SpoolmanError, KeyError):
                continue
            if path.exists() and is_ours(path):
                if self.delete_live and self.delete_live(known["name"]):
                    report.loaded.append(known["name"])
                remove_preset(path)  # the file may be gone already with OrcaSlicer's delete
                report.removed.append(known["name"])
                # Keep watching it: OrcaSlicer may write it back once from memory before restarting.
                new_state[key] = {"name": known["name"], "removed": True}

        self.save_state(new_state)
        return report

    def push_saved(self, name: str) -> Report:
        """Write the settings of a preset just saved in OrcaSlicer to Spoolman."""
        report = Report()
        state = self.state()
        for key, entry in state.items():
            if entry.get("name") != name or entry.get("removed"):
                continue
            saved = read_json(preset_path(self.folder, name))
            edits = edits_in(saved, entry.get("built"))
            if not edits:
                return report
            fids = entry.get("shares_with") or ([int(key)] if key.isdigit() else [])
            pushed = self.push(fids, saved, edits, self.spoolman.fields(), report)
            entry["built"] = {**entry["built"], **{k: saved[k] for k in edits if EXTRA_PREFIX + k in pushed}}
            self.save_state(state)
        return report


def upgrade_state(state: dict) -> dict:
    """Sync state written by the plugin's earlier name: 'generated'/'members' -> 'built'/'shares_with'."""
    for entry in state.values():
        if isinstance(entry, dict):
            if "generated" in entry:
                entry["built"] = entry.pop("generated")
            if "members" in entry:
                entry["shares_with"] = entry.pop("members")
    return state


# --- Active spool in G-code ----------------------------------------------------------------------

BLOCK_BEGIN = "; >>> spoolman active spool"
BLOCK_END = "; <<< spoolman active spool"
TOOL_CHANGE = re.compile(r"^T(\d+)\s*(?:;.*)?$")
FILAMENT_IDS = re.compile(r"^;\s*filament_ids\s*=\s*(.*)$")
FILAMENT_COLOURS = re.compile(r"^;\s*filament_colour\s*=\s*(.*)$")


def split_list(raw: Any) -> list[str]:
    """An OrcaSlicer per-filament option (a list, a JSON list or "a;b") -> one value per filament."""
    if raw is None:
        return []
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("["):
            try:
                raw = json.loads(text)
            except ValueError:
                raw = [text]
        else:
            raw = text.split(";") if text else []
    if not isinstance(raw, (list, tuple)):
        raw = [raw]
    return [str(v).strip().strip('"') for v in raw]


def option_in_gcode(lines: list[str], pattern: re.Pattern) -> list[str]:
    """A per-filament option from the config block OrcaSlicer appends to G-code."""
    for line in reversed(lines):
        match = pattern.match(line.strip())
        if match:
            return split_list(match.group(1))
    return []


def spool_of_preset(filament_id: str) -> int | None:
    """SPOOLMAN_S<n> (a spool's preset) -> n."""
    if filament_id.startswith(ID_PREFIX + "S") and filament_id[len(ID_PREFIX) + 1 :].isdigit():
        return int(filament_id[len(ID_PREFIX) + 1 :])
    return None


def filament_of_preset(filament_id: str) -> int | None:
    """SPOOLMAN_<n> (a filament's preset) -> n."""
    if filament_id.startswith(ID_PREFIX) and filament_id[len(ID_PREFIX) :].isdigit():
        return int(filament_id[len(ID_PREFIX) :])
    return None


def same_colour(a: str | None, b: str | None) -> bool:
    a, b = (a or "").lstrip("#").upper()[:6], (b or "").lstrip("#").upper()[:6]
    return len(a) == 6 and a == b


def likeliest_spool(spools: list[dict], colour: str | None = None) -> dict | None:
    """The spool a print of a per-filament preset most likely runs on.

    Spools whose filament has the slot's colour come first (a shared preset covers several colours),
    then spools with filament left. The most recently used wins, as that's the one on the printer;
    if none was used, the one with the least left, so opened spools get finished first.
    """
    pool = [s for s in spools if not s.get("archived")]
    if not pool:
        return None
    pool = [s for s in pool if same_colour((s.get("filament") or {}).get("color_hex"), colour)] or pool

    def left(spool: dict) -> float:
        value = spool.get("remaining_weight")
        return float(value) if isinstance(value, (int, float)) else float("inf")

    pool = [s for s in pool if left(s) > 0] or pool
    used = [s for s in pool if s.get("last_used")]
    if used:  # ISO 8601 timestamps sort chronologically as text
        return max(used, key=lambda s: (str(s["last_used"]), -left(s)))
    return min(pool, key=lambda s: (left(s), int(s.get("id", 0))))


def spools_by_tool(filament_ids: list[str], spools: list[dict], colours: list[str] | None = None) -> dict[int, int]:
    """Tool index -> spool id for every tool printing with a Spoolman preset."""
    filaments = {int(f["id"]): f for f in ((s.get("filament") or {}) for s in spools) if "id" in f}
    by_share: dict[str, list[dict]] = {}
    for spool in spools:
        if "id" in (spool.get("filament") or {}):
            by_share.setdefault(share_key(spool["filament"]), []).append(spool)
    chosen = {}
    for tool, filament_id in enumerate(filament_ids):
        spool_id = spool_of_preset(filament_id)
        if spool_id is not None:
            chosen[tool] = spool_id
            continue
        fid = filament_of_preset(filament_id)
        if fid is None:
            continue
        colour = colours[tool] if colours and tool < len(colours) else None
        key = share_key(filaments[fid]) if fid in filaments else str(fid)
        spool = likeliest_spool(by_share.get(key, []), colour)
        if spool is not None:
            chosen[tool] = int(spool["id"])
    return chosen


def clean_macro(macro: str) -> str:
    """One G-code line containing {id}; anything else falls back to the default."""
    line = macro.strip().splitlines()[0].strip() if macro.strip() else ""
    return line if "{id}" in line else DEFAULT_MACRO


def add_active_spool(lines: list[str], spools: dict[int, int], macro: str) -> tuple[list[str], list[tuple[int, int]]]:
    """Insert the macro where each filament starts printing: after the first '; filament start gcode'
    and after every tool change (before the first layer when neither is there). Returns the lines and
    the (tool, spool) pairs added; G-code that has the block already is left alone."""
    if not spools or any(BLOCK_BEGIN in line for line in lines):
        return lines, []
    newline = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"

    def block(tool: int) -> str:
        command = macro.replace("{id}", str(int(spools[tool])))
        return f"{BLOCK_BEGIN}{newline}{command}{newline}{BLOCK_END}{newline}"

    out: list[str] = []
    added: list[tuple[int, int]] = []
    started = False
    for line in lines:
        out.append(line)
        text = line.strip()
        if text == "; filament start gcode" and not started:
            started = True
            if 0 in spools:
                out.append(block(0))
                added.append((0, spools[0]))
            continue
        match = TOOL_CHANGE.match(text)
        if match:
            started = True
            tool = int(match.group(1))
            if tool in spools:
                out.append(block(tool))
                added.append((tool, spools[tool]))
    if not started and 0 in spools:
        for index, line in enumerate(out):
            if line.startswith(";LAYER_CHANGE"):
                out.insert(index, block(0))
                added.append((0, spools[0]))
                break
    return out, added


def add_active_spool_to_file(
    path: Path, spoolman: Spoolman, macro: str, filament_ids: list[str] | None = None, colours: list[str] | None = None
) -> list[tuple[int, int]]:
    """Add the active-spool macro to an exported G-code file, in place."""
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as fh:  # keep line endings
        lines = fh.read().splitlines(keepends=True)
    ids = filament_ids or option_in_gcode(lines, FILAMENT_IDS)
    if not any(spool_of_preset(i) is not None or filament_of_preset(i) is not None for i in ids):
        return []
    colours = colours or option_in_gcode(lines, FILAMENT_COLOURS)
    lines, added = add_active_spool(lines, spools_by_tool(ids, spoolman.spools(), colours), macro)
    if added:
        tmp = path.with_name(path.name + ".spoolman.tmp")
        with open(tmp, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
            fh.writelines(lines)
        tmp.replace(path)
    return added


USED_GRAMS = re.compile(r"^;\s*filament used \[g\]\s*=\s*(.*)$")
USED_FILAMENTS = re.compile(r"^;\s*filament:\s*([\d,\s]+)$")


def grams_by_tool(lines: list[str], tools: int) -> dict[int, float]:
    """Tool index -> grams OrcaSlicer estimates the print uses, from the G-code's statistics.

    '; filament used [g] = a, b' lists the filaments the print uses, in the order of the header's
    '; filament: 1,3' (1-based slots); without that header it's one value per slot, or one in all."""
    grams: list[float] = []
    used: list[int] = []
    for line in lines:
        text = line.strip()
        match = USED_GRAMS.match(text)
        if match:
            try:
                grams = [float(v) for v in match.group(1).split(",") if v.strip()]
            except ValueError:
                grams = []
        match = USED_FILAMENTS.match(text)
        if match and not used:
            used = [int(v) - 1 for v in match.group(1).split(",") if v.strip().isdigit()]
    if used and len(used) == len(grams):
        pairs = zip(used, grams, strict=False)
    elif len(grams) == tools or (len(grams) == 1 and tools <= 1):
        pairs = enumerate(grams)
    else:
        return {}
    return {tool: g for tool, g in pairs if g > 0}


def gcode_fingerprint(lines: list[str]) -> str:
    """The same slice exported twice (to a file, then to the printer) has the same fingerprint."""
    digest = hashlib.sha256()
    for line in lines:
        digest.update(line.encode("utf-8", "surrogateescape"))
    return digest.hexdigest()


def book_estimate(
    lines: list[str],
    spoolman: Spoolman,
    filament_ids: list[str],
    colours: list[str],
    ledger_path: Path,
    now: float | None = None,
) -> list[tuple[int, int, float]]:
    """Book the slicer's estimate of each Spoolman spool's use to it, once per G-code.
    Returns (tool, spool, grams) booked."""
    if not any(spool_of_preset(i) is not None or filament_of_preset(i) is not None for i in filament_ids):
        return []
    now = time.time() if now is None else now
    ledger = {
        k: v
        for k, v in (read_json(ledger_path) or {}).items()
        if isinstance(v, (int, float)) and now - v < BOOKED_DAYS * 86400
    }
    fingerprint = gcode_fingerprint(lines)
    if fingerprint in ledger:
        return []
    grams = grams_by_tool(lines, len(filament_ids))
    spools = spools_by_tool(filament_ids, spoolman.spools(), colours)
    booked = []
    for tool, spool in sorted(spools.items()):
        if grams.get(tool):
            spoolman.use(spool, grams[tool])
            booked.append((tool, spool, grams[tool]))
    if booked:
        ledger[fingerprint] = now
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        write_json(ledger_path, ledger)
    return booked


def read_gcode(path: Path) -> list[str]:
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as fh:  # keep line endings
        return fh.read().splitlines(keepends=True)


# --- Pages ---------------------------------------------------------------------------------------

ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#9aa0a6"
stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/>
<circle cx="12" cy="12" r="2.6"/><path d="M12 9.4V3.2M14.25 13.3l5.4 3.1M9.75 13.3l-5.4 3.1"/></svg>"""


def spoolman_tab_html(url: str) -> str:
    """Spoolman's own web UI, full size; a hint while no address is set."""
    body = (
        f'<iframe src="{escape(url, quote=True)}" allow="clipboard-write"></iframe>'
        if url
        else "<p>Set your Spoolman address in Spoolman Settings (Space, then type Spoolman), "
        "then come back to this tab.</p>"
    )
    return (
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        "html,body{margin:0;height:100%;background:#1c1c1f}"
        "iframe{border:0;width:100%;height:100%;display:block}"
        "p{color:#a0a4ab;font:14px/1.5 system-ui,sans-serif;padding:24px;margin:0}"
        f"</style></head><body>{body}</body></html>"
    )


SETTINGS_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><style>
:root { color-scheme: light dark; --bg:#ffffff; --fg:#1f2328; --muted:#59636e; --line:#d0d7de;
  --card:#f6f8fa; --accent:#009688; --ok:#1a7f37; --bad:#cf222e; }
@media (prefers-color-scheme: dark) { :root { --bg:#2d2d31; --fg:#e6e6e6; --muted:#a0a4ab;
  --line:#4a4d52; --card:#36363b; --ok:#3fb950; --bad:#f85149; } }
* { box-sizing:border-box; }
body { margin:0; padding:22px 26px; background:var(--bg); color:var(--fg); font:14px/1.45 system-ui, sans-serif; }
header { display:flex; gap:12px; align-items:center; margin-bottom:18px; }
header svg { width:36px; height:36px; flex:none; }
h1 { font-size:18px; margin:0; } header p { margin:2px 0 0; color:var(--muted); }
section { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:14px 16px; margin-bottom:12px; }
h2 { font-size:12px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); margin:0 0 10px; }
label { display:block; font-weight:600; margin:10px 0 6px; } section > label:first-of-type { margin-top:0; }
input[type=text], select { width:100%; padding:8px 10px; border:1px solid var(--line); border-radius:6px;
  background:var(--bg); color:inherit; font:inherit; }
.check { display:flex; gap:8px; align-items:center; font-weight:400; margin:8px 0 0; }
.hint { margin:6px 0 0; font-size:12px; color:var(--muted); }
.row { display:flex; gap:8px; align-items:center; margin-top:16px; }
button { padding:8px 14px; border-radius:6px; border:1px solid var(--line); background:transparent;
  color:inherit; font:inherit; cursor:pointer; }
button.primary { background:var(--accent); border-color:var(--accent); color:#fff; }
#status { margin-left:6px; } .ok { color:var(--ok); } .bad { color:var(--bad); }
</style></head><body>
<header>__ICON__<div><h1>Spoolman for OrcaSlicer</h1><p>Your spools in OrcaSlicer's filament list.</p></div></header>
<section><h2>Spoolman</h2>
<label for="url">Address</label>
<input id="url" type="text" placeholder="http://192.168.1.50:7912" value="__URL__">
<label class="check"><input id="startup" type="checkbox" __STARTUP__> Sync when OrcaSlicer starts</label>
</section>
<section><h2>Presets</h2>
<label for="profiles">One preset per</label>
<select id="profiles"><option value="spool" __SPOOL__>Spool, named with the filament left (pick spools in the filament list)</option>
<option value="filament" __FILAMENT__>Filament (one preset for all its spools)</option></select>
</section>
<section><h2>Printing</h2>
<label for="booking">Book filament used to the spool</label>
<select id="booking">
<option value="printer" __B_PRINTER__>Printer measures it: Klipper / Moonraker (exact)</option>
<option value="estimate" __B_ESTIMATE__>Slicer's estimate, when the G-code is exported or sent (any printer)</option>
<option value="off" __B_OFF__>Don't book</option></select>
<div id="macro-row"><label for="macro">Command</label>
<input id="macro" type="text" placeholder="__DEFAULT_MACRO__" value="__MACRO__">
<p class="hint"><code>{id}</code> becomes the spool id.</p></div>
<p class="hint">Turn on <b>Set active Spoolman spool</b> in the print settings under Others &gt; Slicing
Pipeline Plugin. With the estimate, a G-code exported and then sent again is booked once.</p>
</section>
__NOTE__
<div class="row"><button class="primary" id="save">Save and sync</button>
<button id="test">Test connection</button><span id="status"></span></div>
<script>
const $ = (id) => document.getElementById(id);
const send = (action) => window.orca.postMessage({action, url: $("url").value, profiles: $("profiles").value,
  sync_on_startup: $("startup").checked, booking: $("booking").value, active_spool_macro: $("macro").value});
const macroRow = () => { $("macro-row").style.display = $("booking").value === "printer" ? "" : "none"; };
$("booking").onchange = macroRow; macroRow();
function status(text, ok) { const s = $("status"); s.textContent = text; s.className = ok ? "ok" : "bad"; }
$("test").onclick = () => { status("Connecting…", true); send("test"); };
$("save").onclick = () => send("save");
window.orca.onMessage((msg) => { if (msg && msg.action === "status") status(msg.text, msg.ok); });
</script></body></html>"""

ICON_INLINE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256"><defs><linearGradient id="bg" x1="0" y1="0" x2="0.6" y2="1"><stop offset="0" stop-color="#3a4a63"/><stop offset="1" stop-color="#141a24"/></linearGradient><radialGradient id="gl" cx="0.42" cy="0.42" r="0.55"><stop offset="0" stop-color="#ffffff" stop-opacity="0.3"/><stop offset="1" stop-color="#ffffff" stop-opacity="0"/></radialGradient><filter id="sh" x="-30%" y="-30%" width="160%" height="160%"><feDropShadow dx="0" dy="4" stdDeviation="6" flood-opacity=".45"/></filter></defs><rect width="256" height="256" rx="56" fill="url(#bg)"/><rect width="256" height="256" rx="56" fill="url(#gl)"/><rect x="1" y="1" width="254" height="254" rx="55" fill="none" stroke="#fff" stroke-opacity=".08" stroke-width="2"/><g transform="translate(112,122) scale(4.0) translate(-32.1,-32)"><path d="M13.84,50.354a19.7,19.7,0,0,0,13.883,5.79A19.944,19.944,0,0,0,41.858,22.182Z" style="fill:#292826"/><path d="M41.858,22.181,13.84,50.354l.061.059A220.548,220.548,0,0,0,46.378,29.277a19.964,19.964,0,0,0-4.52-7.1" style="fill:#009789"/><path d="M36.381,7.856A19.943,19.943,0,0,0,22.327,41.818L50.345,13.646a19.693,19.693,0,0,0-13.964-5.79" style="fill:#292826"/><path d="M36.381,7.856A19.636,19.636,0,0,0,26.04,10.782a22.742,22.742,0,0,0-5.91-.745,23.084,23.084,0,0,0-9.477,2.124.632.632,0,0,0,.129,1.191,13.52,13.52,0,0,1,8.069,5.137A20.06,20.06,0,0,0,17.41,33.534a19.873,19.873,0,0,1,2-3.488c1.819-2.5,3.743-3.8,6.585-5.723,2.093-1.416,5-3.077,13.359-6.512a28.421,28.421,0,0,0,6.12-2.821c1.4-.831,2.461-1.615,2.8-2.842.024-.086.045-.172.065-.256A19.655,19.655,0,0,0,36.381,7.856" style="fill:#262523"/><path d="M39.69,14.551c.727,1.285-.728,3.495-3.249,4.937s-5.154,1.569-5.88.284.727-3.495,3.248-4.937,5.154-1.569,5.881-.284" style="fill:#fff"/></g><g filter="url(#sh)"><circle cx="184" cy="184" r="57" fill="#dc7734"/><g transform="translate(184,184) scale(48)"><g transform="scale(0.011111111111111112) translate(-110,-110)"><g id="bajrpvpoPMPegFQ9fLbAW"><path style="stroke:#598ec7;stroke-width:0;stroke-dasharray:none;stroke-linecap:butt;stroke-dashoffset:0;stroke-linejoin:miter;stroke-miterlimit:4;fill:#343434;fill-rule:nonzero;opacity:1" stroke-linecap="round" d="M 0 -22.46181 C 12.39892 -22.46181 22.46181 -12.39892 22.46181 0 C 22.46181 12.39892 12.39892 22.46181 0 22.46181 C -12.39892 22.46181 -22.46181 12.39892 -22.46181 0 C -22.46181 -12.39892 -12.39892 -22.46181 0 -22.46181 z" transform="matrix(4.0068 0 0 4.0068 110 110) translate(0, 0)" vector-effect="non-scaling-stroke"/></g><g id="uzP7ffSaxXnc8ieJ8GKAi"><path style="stroke:#fff;stroke-width:0;stroke-dasharray:none;stroke-linecap:butt;stroke-dashoffset:0;stroke-linejoin:miter;stroke-miterlimit:4;fill:#111;fill-rule:nonzero;opacity:1" stroke-linecap="round" d="M -33.16071 25.30347 C -35.26675 24.713710000000003 -37.021860000000004 23.25476 -37.98653 21.29195 C -38.95121 19.32914 -39.0341 17.04834 -38.21447 15.020669999999999 L -38.21447 15.020669999999999 L -38.21447 15.020669999999999 C -28.42178 -9.205020000000001 -9.211359999999999 -28.41564 15.014230000000005 -38.20859 L 15.047580000000005 -38.22207 L 15.047580000000005 -38.22207 C 17.067020000000007 -39.03841 19.338600000000007 -38.95586 21.293460000000003 -37.995110000000004 C 23.248330000000003 -37.03435 24.701380000000004 -35.286350000000006 25.288750000000004 -33.188840000000006 L 37.998650000000005 12.198379999999993 L 37.998650000000005 12.198379999999993 C 40.03828000000001 19.481909999999992 37.990640000000006 27.299259999999993 32.64228000000001 32.64761999999999 C 27.293920000000007 37.99597999999999 19.476570000000006 40.04361999999999 12.193040000000007 38.00398999999999 z" transform="matrix(-0.6562947252 0.6562947252 -0.6562947252 -0.6562947252 170 110) translate(-7.913e-7, 0.0000091739)" vector-effect="non-scaling-stroke"/></g><g id="sLvjm8ckG9Tn4B020NjmX"><path style="stroke:#fff;stroke-width:0;stroke-dasharray:none;stroke-linecap:butt;stroke-dashoffset:0;stroke-linejoin:miter;stroke-miterlimit:4;fill:#bebebe;fill-rule:nonzero;opacity:1" stroke-linecap="round" d="M -29.98183 19.80196 L -29.17187 17.09468 L -29.17187 17.09468 C -22.390079999999998 -5.573499999999999 -4.466099999999997 -23.18579 18.31756 -29.568920000000002 L 19.88717 -30.008660000000003 L 29.21402 3.473359999999996 L 29.21402 3.473359999999996 C 31.243070000000003 10.757369999999996 29.183770000000003 18.569419999999994 23.82768 23.906659999999995 C 18.47159 29.243899999999996 10.652330000000001 31.275649999999995 3.375510000000002 29.220929999999996 z" transform="matrix(-0.6562947251 0.6562947251 -0.6562947251 -0.6562947251 158.4921266728 110.0839790702) translate(-0.0000037498, -3.945e-7)" vector-effect="non-scaling-stroke"/></g><g id="itojFe0oOsJTunxHV6_ba"><path style="stroke:#fff;stroke-width:0;stroke-dasharray:none;stroke-linecap:butt;stroke-dashoffset:0;stroke-linejoin:miter;stroke-miterlimit:4;fill:#111;fill-rule:nonzero;opacity:1" stroke-linecap="round" d="M -33.16071 25.30347 C -35.26675 24.713710000000003 -37.021860000000004 23.25476 -37.98653 21.29195 C -38.95121 19.32914 -39.0341 17.04834 -38.21447 15.020669999999999 L -38.21447 15.020669999999999 L -38.21447 15.020669999999999 C -28.42178 -9.205020000000001 -9.211359999999999 -28.41564 15.014230000000005 -38.20859 L 15.047580000000005 -38.22207 L 15.047580000000005 -38.22207 C 17.067020000000007 -39.03841 19.338600000000007 -38.95586 21.293460000000003 -37.995110000000004 C 23.248330000000003 -37.03435 24.701380000000004 -35.286350000000006 25.288750000000004 -33.188840000000006 L 37.998650000000005 12.198379999999993 L 37.998650000000005 12.198379999999993 C 40.03828000000001 19.481909999999992 37.990640000000006 27.299259999999993 32.64228000000001 32.64761999999999 C 27.293920000000007 37.99597999999999 19.476570000000006 40.04361999999999 12.193040000000007 38.00398999999999 z" transform="matrix(-0.2402205418 -0.8965152669 0.8965152669 -0.2402205418 81.095890411 162.7397260274) translate(-7.913e-7, 0.0000091739)" vector-effect="non-scaling-stroke"/></g><g id="-SRJJg6dkRVX31Lo1Y4pF"><path style="stroke:#fff;stroke-width:0;stroke-dasharray:none;stroke-linecap:butt;stroke-dashoffset:0;stroke-linejoin:miter;stroke-miterlimit:4;fill:#bebebe;fill-rule:nonzero;opacity:1" stroke-linecap="round" d="M -29.98183 19.80196 L -29.17187 17.09468 L -29.17187 17.09468 C -22.390079999999998 -5.573499999999999 -4.466099999999997 -23.18579 18.31756 -29.568920000000002 L 19.88717 -30.008660000000003 L 29.21402 3.473359999999996 L 29.21402 3.473359999999996 C 31.243070000000003 10.757369999999996 29.183770000000003 18.569419999999994 23.82768 23.906659999999995 C 18.47159 29.243899999999996 10.652330000000001 31.275649999999995 3.375510000000002 29.220929999999996 z" transform="matrix(-0.2402205418 -0.8965152669 0.8965152669 -0.2402205418 86.7770990664 152.7316258474) translate(-0.0000037498, -3.945e-7)" vector-effect="non-scaling-stroke"/></g><g id="Okowo2lxooMVge1Zf9juM"><path style="stroke:#fff;stroke-width:0;stroke-dasharray:none;stroke-linecap:butt;stroke-dashoffset:0;stroke-linejoin:miter;stroke-miterlimit:4;fill:#111;fill-rule:nonzero;opacity:1" stroke-linecap="round" d="M -33.16071 25.30347 C -35.26675 24.713710000000003 -37.021860000000004 23.25476 -37.98653 21.29195 C -38.95121 19.32914 -39.0341 17.04834 -38.21447 15.020669999999999 L -38.21447 15.020669999999999 L -38.21447 15.020669999999999 C -28.42178 -9.205020000000001 -9.211359999999999 -28.41564 15.014230000000005 -38.20859 L 15.047580000000005 -38.22207 L 15.047580000000005 -38.22207 C 17.067020000000007 -39.03841 19.338600000000007 -38.95586 21.293460000000003 -37.995110000000004 C 23.248330000000003 -37.03435 24.701380000000004 -35.286350000000006 25.288750000000004 -33.188840000000006 L 37.998650000000005 12.198379999999993 L 37.998650000000005 12.198379999999993 C 40.03828000000001 19.481909999999992 37.990640000000006 27.299259999999993 32.64228000000001 32.64761999999999 C 27.293920000000007 37.99597999999999 19.476570000000006 40.04361999999999 12.193040000000007 38.00398999999999 z" transform="matrix(0.8965152669 0.2402205418 -0.2402205418 0.8965152669 80.6849315069 58.4840992287) translate(-7.913e-7, 0.0000091739)" vector-effect="non-scaling-stroke"/></g><g id="9DKPKJNmrFA1_5WNxgrse"><path style="stroke:#fff;stroke-width:0;stroke-dasharray:none;stroke-linecap:butt;stroke-dashoffset:0;stroke-linejoin:miter;stroke-miterlimit:4;fill:#bebebe;fill-rule:nonzero;opacity:1" stroke-linecap="round" d="M -29.98183 19.80196 L -29.17187 17.09468 L -29.17187 17.09468 C -22.390079999999998 -5.573499999999999 -4.466099999999997 -23.18579 18.31756 -29.568920000000002 L 19.88717 -30.008660000000003 L 29.21402 3.473359999999996 L 29.21402 3.473359999999996 C 31.243070000000003 10.757369999999996 29.183770000000003 18.569419999999994 23.82768 23.906659999999995 C 18.47159 29.243899999999996 10.652330000000001 31.275649999999995 3.375510000000002 29.220929999999996 z" transform="matrix(0.8965152669 0.2402205418 -0.2402205418 0.8965152669 86.5115961787 68.4082203385) translate(-0.0000037498, -3.945e-7)" vector-effect="non-scaling-stroke"/></g></g></g></g></svg>"""

LIVE_NOTE = (
    "Loading changes without a restart needs an OrcaSlicer 2.6 nightly build. On this version, "
    "restart OrcaSlicer after a sync that changes presets."
)


# --- OrcaSlicer ----------------------------------------------------------------------------------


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


def event_name(event: Any) -> str:
    name = getattr(event, "name", None)
    return str(name) if name else str(event).rsplit(".", 1)[-1]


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
