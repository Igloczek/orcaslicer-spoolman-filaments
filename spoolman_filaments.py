# /// script
# dependencies = []
# [tool.orcaslicer.plugin]
# name = "Spoolman Filaments"
# description = "One filament profile per Spoolman filament, kept in sync with Spoolman both ways"
# author = "Pablo Saura"
# version = "0.1.1"
# ///

"""Spoolman Filaments: one OrcaSlicer filament profile per Spoolman filament.

Every Spoolman filament with an active spool gets a standalone filament profile
named "<filament> [Spoolman <id>]" with filament_id "SPOOLMAN_<id>". Its
settings come from the best-matching OrcaSlicer system profile, then
Spoolman's own fields, then Spoolman's "orca_<setting>" extra fields. Saving
one of these profiles in OrcaSlicer writes the edited settings back to those
extra fields, so Spoolman stays the source of truth.

OrcaSlicer builds that select a lane's profile from its Spoolman spool (e.g.
AFC lanes reported through Moonraker) pick these profiles by filament_id.
"""

from __future__ import annotations

import base64
import http.client
import json
import queue
import re
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from typing import Any, Callable

try:
    import orca
except ImportError:  # unit tests and tooling import the sync logic without OrcaSlicer
    orca = None

PLUGIN_NAME = "Spoolman Filaments"
FILAMENT_ID_PREFIX = "SPOOLMAN_"
EXTRA_PREFIX = "orca_"
# Filaments with the same value in this Spoolman field share one OrcaSlicer profile.
PROFILE_FIELD = "orca_profile"
DEFAULT_MACRO = "SET_ACTIVE_SPOOL ID={id}"
DEFAULT_SETTINGS = {"spoolman_url": "", "sync_on_startup": True, "set_active_spool": True,
                    "active_spool_macro": DEFAULT_MACRO, "spool_panel": True}

# Settings that get a Spoolman extra field ("orca_<key>") so they sync both ways.
# Keys match PipSpool's, so Spoolman servers it already set up keep working.
SYNCED_SETTINGS: dict[str, tuple[str, str, str | None]] = {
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
    "fan_min_speed": ("Fan min speed", "integer", "%"),
    "fan_max_speed": ("Fan max speed", "integer", "%"),
    "filament_density": ("Density", "float", "g/cm³"),
    "filament_diameter": ("Diameter", "float", "mm"),
    "filament_cost": ("Cost", "float", "per kg"),
    "filament_notes": ("Notes", "text", None),
}

PLATE_TEMP_KEYS = [k for k in SYNCED_SETTINGS if k.endswith("plate_temp") or k.endswith("plate_temp_initial_layer")]

# Keys copied from a system profile that describe that profile rather than the filament.
PARENT_SKIP_KEYS = {
    "inherits", "compatible_printers", "compatible_printers_condition", "compatible_prints",
    "compatible_prints_condition", "filament_settings_id", "filament_id", "setting_id", "name", "from",
    "instantiation", "description", "version", "renamed_from",
}
# Keys the plugin always owns; never treated as edits made in OrcaSlicer.
OWNED_KEYS = {"name", "inherits", "from", "version", "filament_id", "filament_settings_id",
              "compatible_printers", "compatible_printers_condition"}


def log(message: str) -> None:
    print(f"[{PLUGIN_NAME}] {message}", flush=True)


# --- Spoolman ------------------------------------------------------------------------------------

class SpoolmanError(RuntimeError):
    pass


class Spoolman:
    def __init__(self, base_url: str, timeout: float = 10):
        self.base_url = normalize_url(base_url)
        self.display_url = redact_url(self.base_url)
        self.timeout = timeout

    def request(self, method: str, path: str, body: Any = None) -> Any:
        parsed = urllib.parse.urlsplit(self.base_url + path)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise SpoolmanError(f"Not an http(s) URL: {self.display_url}")
        # HTTPSConnection verifies the server certificate against the system CAs.
        conn_type = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        conn = conn_type(parsed.hostname, parsed.port, timeout=self.timeout)
        target = urllib.parse.urlunsplit(("", "", parsed.path, parsed.query, ""))
        headers = {"Accept": "application/json"}
        if parsed.username is not None:
            # Credentials in the URL (https://user:pass@host) are sent as HTTP Basic auth.
            userinfo = f"{urllib.parse.unquote(parsed.username)}:{urllib.parse.unquote(parsed.password or '')}"
            headers["Authorization"] = "Basic " + base64.b64encode(userinfo.encode()).decode()
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        try:
            conn.request(method, target, body=data, headers=headers)
            resp = conn.getresponse()
            payload = resp.read()
        except OSError as exc:
            raise SpoolmanError(f"Cannot reach Spoolman at {self.display_url}: {exc}") from exc
        finally:
            conn.close()
        if resp.status >= 400:
            raise SpoolmanError(f"Spoolman {method} {path}: HTTP {resp.status}")
        try:
            return json.loads(payload) if payload else None
        except ValueError as exc:
            raise SpoolmanError(f"Spoolman {method} {path}: the reply is not JSON; is {self.display_url} "
                                "the Spoolman address?") from exc

    def active_spools(self) -> list[dict]:
        """Every non-archived spool, with its filament."""
        return [s for s in self.request("GET", "/api/v1/spool?allow_archived=false") or []
                if isinstance(s, dict) and not s.get("archived")]

    def active_filaments(self) -> dict[int, dict]:
        """Filaments with at least one non-archived spool, keyed by filament id."""
        filaments: dict[int, dict] = {}
        for spool in self.active_spools():
            filament = spool.get("filament") or {}
            if not spool.get("archived") and "id" in filament:
                filaments.setdefault(int(filament["id"]), filament)
        return filaments

    def filament_fields(self) -> dict[str, dict]:
        return {f["key"]: f for f in self.request("GET", "/api/v1/field/filament") or []}

    def ensure_fields(self, existing: dict[str, dict]) -> list[str]:
        """Create the missing orca_<setting> extra fields. Existing fields are left alone."""
        created = []
        order = 100 + len(existing)
        for key, (label, kind, unit) in SYNCED_SETTINGS.items():
            field_key = EXTRA_PREFIX + key
            if field_key in existing:
                continue
            definition = {"name": f"Orca: {label}", "field_type": kind, "order": order}
            if unit and kind in ("integer", "float"):
                definition["unit"] = unit
            self.request("POST", f"/api/v1/field/filament/{field_key}", definition)
            created.append(field_key)
            order += 1
        if PROFILE_FIELD not in existing:
            self.request("POST", f"/api/v1/field/filament/{PROFILE_FIELD}",
                         {"name": "Orca: Profile (filaments with the same value share it)",
                          "field_type": "text", "order": order})
            created.append(PROFILE_FIELD)
        return created

    def update_filament_extra(self, filament_id: int, extra: dict[str, str]) -> None:
        self.request("PATCH", f"/api/v1/filament/{int(filament_id)}", {"extra": extra})


def normalize_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if url and "://" not in url:
        url = "http://" + url
    return url


def redact_url(url: str) -> str:
    """The URL without any user:password part, for messages and logs."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.username is None and parsed.password is None:
        return url
    host = parsed.hostname or ""
    netloc = f"{host}:{parsed.port}" if parsed.port else host
    return urllib.parse.urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))


def decode_extra(value: Any) -> Any:
    """Spoolman extra values are JSON-encoded, sometimes more than once."""
    for _ in range(3):
        if not isinstance(value, str):
            break
        try:
            value = json.loads(value)
        except ValueError:
            break
    return value


def encode_extra(field_def: dict, value: Any) -> str | None:
    """Encode an OrcaSlicer profile value for a Spoolman extra field."""
    if isinstance(value, list) and field_def.get("field_type") == "text" and len(value) != 1:
        return json.dumps(json.dumps(value, separators=(",", ":")))
    value = canonical(value)
    if value is None or value == "" or value == "nil":
        return None
    kind = field_def.get("field_type")
    try:
        if kind == "integer":
            value = int(float(value))
        elif kind == "float":
            value = float(value)
        elif kind == "boolean":
            value = str(value).strip().lower() in ("1", "true", "yes", "on", "1.0")
        elif kind == "choice":
            if str(value) not in (field_def.get("choices") or []):
                return None
            value = str(value)
        else:
            value = str(value)
    except (TypeError, ValueError):
        return None
    return json.dumps(value)


def normalize_material(material: str) -> str:
    """'Flexible (TPU)' -> 'TPU': Spoolman names often carry the base type in parentheses."""
    match = re.search(r"\(([^)]+)\)", material or "")
    return (match.group(1) if match else material or "").strip()


def base_material(material: str) -> str:
    """'PLA+' / 'PETG Plus' -> 'PLA' / 'PETG': OrcaSlicer files "plus" filaments under the base type."""
    return re.sub(r"\s*(\+|\bplus)$", "", material, flags=re.IGNORECASE).strip() or material


# --- Values --------------------------------------------------------------------------------------

def fmt(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def first_serialized(value: str | None) -> str:
    """First element of an OrcaSlicer serialized value ('"PLA";"PETG"', 'PLA', '1.2,1.3')."""
    if not value:
        return ""
    value = value.strip()
    if value.startswith('"'):
        match = re.match(r'"((?:[^"\\]|\\.)*)"', value)
        if match:
            return match.group(1).replace('\\"', '"').replace("\\\\", "\\")
    return re.split(r"[;,]", value, maxsplit=1)[0].strip()


def canonical(value: Any) -> Any:
    """Compare OrcaSlicer values independent of their JSON form (["250"], "250", '"text"')."""
    if isinstance(value, list):
        if len(value) != 1:
            return [canonical(v) for v in value]
        value = value[0]
    if isinstance(value, str):
        text = value
        quoted = value.strip()
        if len(quoted) >= 2 and quoted[0] == quoted[-1] == '"':
            try:
                text = json.loads(quoted)
            except ValueError:
                text = quoted[1:-1]
        try:
            number = float(text.strip())
            return int(number) if number.is_integer() else number
        except (TypeError, ValueError):
            return text
    return value


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9+]+", (text or "").lower())


# --- Profiles ------------------------------------------------------------------------------------

@dataclass
class SystemFilament:
    name: str
    vendor: str
    material: str
    compatible: bool


class Catalog:
    """System filament profiles to build from. The plugin reads them from OrcaSlicer."""

    def __init__(self, filaments: list[SystemFilament], config_of: Callable[[str], dict[str, str]]):
        self.filaments = filaments
        self.config_of = config_of


def host_catalog() -> Catalog:
    collection = orca.host.preset_bundle().filaments
    filaments = []
    for name in collection.preset_names():
        preset = collection.find_preset(name)
        if preset is None or not preset.is_system or not preset.is_visible:
            continue
        filaments.append(SystemFilament(
            name=name,
            vendor=first_serialized(preset.config_value("filament_vendor")),
            material=first_serialized(preset.config_value("filament_type")),
            compatible=bool(preset.is_compatible),
        ))

    def config_of(name: str) -> dict[str, str]:
        preset = collection.find_preset(name)
        return {key: preset.config_value(key) for key in preset.config_keys()}

    return Catalog(filaments, config_of)


def choose_parent(catalog: Catalog, filament: dict, material: str) -> str | None:
    """The system profile closest to a Spoolman filament: same material, same vendor if possible,
    sharing the name's modifiers ("Matte", "PRO", "Silk"...), compatible with the current printer."""
    vendor = ((filament.get("vendor") or {}).get("name") or "").lower()
    name_words = set(words(filament.get("name", ""))) - set(words(vendor)) - set(words(material))
    best, best_key = None, None
    for candidate in catalog.filaments:
        if candidate.material.upper() != material.upper():
            continue
        candidate_vendor = candidate.vendor.lower()
        if candidate_vendor == vendor and vendor:
            score = 10
        elif candidate_vendor == "generic":
            score = 0
        else:
            continue
        base = candidate.name.split(" @")[0]
        modifiers = set(words(base)) - set(words(candidate_vendor)) - set(words(material))
        score += 3 * len(modifiers & name_words) - 3 * len(modifiers - name_words)
        score += 2 if candidate.compatible else -5
        # On a tie the printer-specific variant ("@Elegoo Centauri") beats the portable "@System" one.
        key = (score, not candidate.name.endswith("@System"), candidate.name)
        if best_key is None or key > best_key:
            best, best_key = candidate.name, key
    return best


def profile_name(filament: dict) -> str:
    vendor = (filament.get("vendor") or {}).get("name") or ""
    name = filament.get("name") or f"Filament {filament['id']}"
    if vendor and not name.lower().startswith(vendor.lower()):
        name = f"{vendor} {name}"
    return f"{clean_name(name) or 'Filament'} [Spoolman {int(filament['id'])}]"


def clean_name(name: str) -> str:
    # '@' would make OrcaSlicer restrict the profile to the printer named after it. The name is
    # also the file name: no path separators, reserved characters or control characters.
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f@]', " ", str(name))
    return " ".join(name.split()).strip(" .")[:80]


def shared_profile(filament: dict) -> str:
    """The profile name set in the filament's orca_profile field, or "" for a profile of its own."""
    value = decode_extra((filament.get("extra") or {}).get(PROFILE_FIELD))
    return clean_name(value) if isinstance(value, str) else ""


def group_key(filament: dict) -> str:
    shared = shared_profile(filament)
    return f"profile:{shared.lower()}" if shared else str(int(filament["id"]))


def group_filaments(filaments: dict[int, dict]) -> dict[str, list[dict]]:
    """Filaments by the profile they use; the first of each list (lowest id) leads the profile."""
    groups: dict[str, list[dict]] = {}
    for fid in sorted(filaments):
        groups.setdefault(group_key(filaments[fid]), []).append(filaments[fid])
    return groups


def group_profile_name(members: list[dict]) -> str:
    shared = shared_profile(members[0])
    return f"{shared} [Spoolman]" if shared else profile_name(members[0])


def generate(catalog: Catalog, filament: dict, version: str, name: str | None = None) -> tuple[dict, str]:
    """The profile for a filament; `name` overrides the profile name (shared profiles)."""
    material = normalize_material(filament.get("material") or "")
    parent = choose_parent(catalog, filament, material)
    if parent is None and base_material(material) != material:
        material = base_material(material)
        parent = choose_parent(catalog, filament, material)
    if parent is None:
        raise SpoolmanError(f"No system profile for material {material!r} ({filament.get('name')})")
    profile: dict[str, Any] = {k: v for k, v in catalog.config_of(parent).items()
                               if k not in PARENT_SKIP_KEYS and v is not None}

    def put(key: str, value: Any) -> None:
        if value is not None and value != "":
            profile[key] = [fmt(value)]

    put("filament_type", material)
    put("filament_vendor", (filament.get("vendor") or {}).get("name"))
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
        for key in PLATE_TEMP_KEYS:
            put(key, filament["settings_bed_temp"])

    for key, raw in (filament.get("extra") or {}).items():
        # Only the settings this plugin defines. Anyone who can edit Spoolman could otherwise put,
        # say, start G-code into every print through an orca_filament_start_gcode field.
        if not key.startswith(EXTRA_PREFIX) or key[len(EXTRA_PREFIX):] not in SYNCED_SETTINGS:
            continue
        value = decode_extra(raw)
        if isinstance(value, list):
            if any(str(v).strip('"') for v in value):
                profile[key[len(EXTRA_PREFIX):]] = [str(v) for v in value]
            continue
        if isinstance(value, str) and value.strip('"') == "":
            continue
        put(key[len(EXTRA_PREFIX):], value)

    name = name or profile_name(filament)
    profile.update({
        "name": name,
        "inherits": "",
        "from": "User",
        "version": version,
        "filament_id": f"{FILAMENT_ID_PREFIX}{filament['id']}",
        "filament_settings_id": [name],
        "compatible_printers": [],
        "compatible_printers_condition": "",
    })
    return profile, parent


def find_edits(existing: dict | None, last_generated: dict | None) -> list[str]:
    """Generated keys whose value was changed in OrcaSlicer since the plugin last wrote them."""
    if not existing or not last_generated:
        return []
    return [key for key, value in existing.items()
            if key not in OWNED_KEYS and key in last_generated
            and canonical(value) != canonical(last_generated[key])]


def merge(desired: dict, existing: dict | None, edits: list[str]) -> dict:
    """Desired profile plus the OrcaSlicer edits and the keys OrcaSlicer added when saving."""
    merged = dict(desired)
    for key, value in (existing or {}).items():
        if key in OWNED_KEYS:
            continue
        if key in edits or key not in merged:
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
    keys = ["sync_info", "user_id", "setting_id", "base_id", "updated_time"]
    path.write_text("".join(f"{k} = {info.get(k, '')}\n" for k in keys))


def profile_path(profile_dir: Path, name: str) -> Path:
    """The file for a profile name, refusing anything that would land outside profile_dir."""
    path = profile_dir / f"{name}.json"
    if path.resolve().parent != profile_dir.resolve():
        raise SpoolmanError(f"Refusing unsafe profile name {name!r}")
    return path


def is_ours(path: Path) -> bool:
    """True when the file is missing or is a profile this plugin wrote (never a user's own profile)."""
    if not path.exists():
        return True
    data = read_json(path)
    return isinstance(data, dict) and str(data.get("filament_id", "")).startswith(FILAMENT_ID_PREFIX)


def remove_profile(path: Path) -> None:
    """Delete a profile. One already in the Orca cloud keeps its .info marked for deletion: OrcaSlicer
    then deletes the cloud copy on its next start, instead of restoring it from the cloud."""
    path.unlink(missing_ok=True)
    info_path = path.with_suffix(".info")
    info = read_info(info_path)
    if info.get("setting_id"):
        write_info(info_path, {**info, "sync_info": "delete"})
    else:
        info_path.unlink(missing_ok=True)


def write_profile(path: Path, profile: dict, old_path: Path) -> None:
    old_info = read_info(old_path.with_suffix(".info"))
    if old_path != path:
        old_path.unlink(missing_ok=True)
        old_path.with_suffix(".info").unlink(missing_ok=True)
    write_json(path, profile)
    if old_info.get("setting_id"):
        # Already in the Orca cloud: mark the newer local version for upload so the cloud copy
        # does not overwrite it.
        write_info(path.with_suffix(".info"),
                   {**old_info, "sync_info": "update", "updated_time": str(int(time.time()))})
    else:
        # No .info: OrcaSlicer uploads it as a new profile. A setting_id without sync_info would make
        # it look uploaded already, and the cloud sync would delete it as removed remotely.
        path.with_suffix(".info").unlink(missing_ok=True)


# --- Sync ----------------------------------------------------------------------------------------

@dataclass
class Report:
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    pushed: list[str] = field(default_factory=list)
    fields_created: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    loaded: list[str] = field(default_factory=list)  # applied to the running OrcaSlicer already
    restart_hint: str = ""

    @property
    def changed(self) -> bool:
        return bool(self.created or self.updated or self.removed)

    @property
    def restart_needed(self) -> bool:
        return any(n not in self.loaded for n in self.created + self.updated + self.removed)

    def summary(self) -> str:
        lines = []
        for label, items in (("Created", self.created), ("Updated", self.updated), ("Removed", self.removed),
                             ("Saved to Spoolman", self.pushed), ("New Spoolman fields", self.fields_created),
                             ("Errors", self.errors)):
            if items:
                lines.append(f"{label}:\n  " + "\n  ".join(items))
        if not lines:
            return "All filament profiles are up to date."
        if self.restart_needed:
            lines.append("Restart OrcaSlicer to load the changed profiles." + (f"\n{self.restart_hint}" if self.restart_hint else ""))
        return "\n\n".join(lines)


class Syncer:
    """Spoolman <-> profile files. Independent of OrcaSlicer so it can be tested on its own."""

    def __init__(self, spoolman: Spoolman, catalog: Catalog, profile_dir: Path, state_path: Path,
                 version: str = "2.5.0.0", delete_live: Callable[[str], bool] | None = None):
        self.spoolman = spoolman
        # Deletes a profile from the running OrcaSlicer (file and cloud copy); False if it can't.
        self.delete_live = delete_live
        self.catalog = catalog
        self.profile_dir = profile_dir
        self.state_path = state_path
        self.version = version

    def load_state(self) -> dict:
        return read_json(self.state_path) or {}

    def save_state(self, state: dict) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        write_json(self.state_path, state)

    def push_edits(self, fids: list[int], existing: dict, edits: list[str], fields: dict[str, dict],
                   report: Report) -> dict[str, str]:
        extra = {}
        for key in edits:
            if key not in SYNCED_SETTINGS:
                continue
            field_def = fields.get(EXTRA_PREFIX + key)
            encoded = encode_extra(field_def, existing[key]) if field_def else None
            if encoded is not None:
                extra[EXTRA_PREFIX + key] = encoded
        if extra:
            # A shared profile's settings belong to every filament that uses it.
            for fid in fids:
                self.spoolman.update_filament_extra(fid, extra)
            report.pushed.append(f"{existing.get('name', fid)}: "
                                 + ", ".join(k[len(EXTRA_PREFIX):] for k in extra))
        return extra

    def sync(self) -> Report:
        report = Report()
        state = self.load_state()
        filaments = self.spoolman.active_filaments()
        fields = self.spoolman.filament_fields()
        report.fields_created = self.spoolman.ensure_fields(fields)
        if report.fields_created:
            fields = self.spoolman.filament_fields()
        self.profile_dir.mkdir(parents=True, exist_ok=True)

        new_state: dict[str, dict] = {}
        for key, members in group_filaments(filaments).items():
            previous = state.get(key, {})
            filament = members[0]
            fids = [int(m["id"]) for m in members]
            try:
                name = group_profile_name(members)
                path = profile_path(self.profile_dir, name)
                old_path = profile_path(self.profile_dir, previous["name"]) if previous.get("name") else path
                for target in {path, old_path}:
                    if not is_ours(target):
                        raise SpoolmanError(f"{target.name} is not a Spoolman Filaments profile; "
                                            "rename it to let the plugin manage this filament")
                existing = read_json(old_path)
                desired, parent = generate(self.catalog, filament, self.version, name)
                edits = find_edits(existing, previous.get("generated"))
                pushed = self.push_edits(fids, existing, edits, fields, report) if edits else {}
                if pushed:
                    filament = dict(filament, extra={**(filament.get("extra") or {}), **pushed})
                    desired, parent = generate(self.catalog, filament, self.version, name)
                profile = merge(desired, existing, edits)
            except SpoolmanError as exc:
                report.errors.append(str(exc))
                if previous:
                    new_state[key] = previous
                continue
            new_state[key] = {"name": name, "parent": parent, "generated": desired, "members": fids}
            if existing == profile and old_path == path:
                continue
            write_profile(path, profile, old_path)
            (report.updated if existing else report.created).append(name)

        in_use = {entry["name"] for entry in new_state.values()}
        for fid, previous in state.items():
            if fid in new_state or previous.get("name") in in_use:
                continue
            try:
                path = profile_path(self.profile_dir, previous["name"])
            except (SpoolmanError, KeyError):
                continue
            if path.exists() and is_ours(path):
                if self.delete_live and self.delete_live(previous["name"]):
                    report.loaded.append(previous["name"])
                remove_profile(path)  # no-op for the file when OrcaSlicer already deleted it
                report.removed.append(previous["name"])
                # Keep watching it: OrcaSlicer may write it back once from memory before restarting.
                new_state[fid] = {"name": previous["name"], "removed": True}

        self.save_state(new_state)
        return report

    def push_saved(self, preset_name: str) -> Report:
        """Write the settings of a just-saved profile back to Spoolman."""
        report = Report()
        state = self.load_state()
        for fid, entry in state.items():
            if entry.get("name") != preset_name or entry.get("removed"):
                continue
            existing = read_json(profile_path(self.profile_dir, preset_name))
            edits = find_edits(existing, entry.get("generated"))
            if not edits:
                return report
            fids = entry.get("members") or ([int(fid)] if fid.isdigit() else [])
            pushed = self.push_edits(fids, existing, edits, self.spoolman.filament_fields(), report)
            generated = dict(entry["generated"])
            for key in edits:
                if EXTRA_PREFIX + key in pushed:
                    generated[key] = existing[key]
            entry["generated"] = generated
            self.save_state(state)
        return report


# --- Active spool in G-code ----------------------------------------------------------------------

MARK_BEGIN = "; >>> spoolman active spool"
MARK_END = "; <<< spoolman active spool"
TOOL_CHANGE_RE = re.compile(r"^T(\d+)\s*(?:;.*)?$")
FILAMENT_IDS_RE = re.compile(r"^;\s*filament_ids\s*=\s*(.*)$")
FILAMENT_COLOUR_RE = re.compile(r"^;\s*filament_colour\s*=\s*(.*)$")


def parse_filament_ids(raw: Any) -> list[str]:
    """filament_ids as OrcaSlicer reports it (a list, a JSON list or "a;b") -> one id per filament."""
    if raw is None:
        return []
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("["):
            try:
                raw = json.loads(text)
            except ValueError:
                raw = text
        else:
            raw = text.split(";")
    if isinstance(raw, (list, tuple)):
        return [str(item).strip().strip('"') for item in raw]
    return [str(raw).strip()]


def config_list_in_gcode(lines: list[str], pattern: re.Pattern) -> list[str]:
    """A per-filament setting from the config block OrcaSlicer appends to the G-code."""
    for line in reversed(lines):
        match = pattern.match(line.strip())
        if match:
            return parse_filament_ids(match.group(1))
    return []


def filament_ids_in_gcode(lines: list[str]) -> list[str]:
    return config_list_in_gcode(lines, FILAMENT_IDS_RE)


def same_colour(a: str | None, b: str | None) -> bool:
    a, b = (a or "").lstrip("#").upper()[:6], (b or "").lstrip("#").upper()[:6]
    return len(a) == 6 and a == b


def spoolman_filament_id(filament_id: str) -> int | None:
    """SPOOLMAN_<n> -> n; any other profile -> None."""
    if not filament_id.startswith(FILAMENT_ID_PREFIX):
        return None
    try:
        return int(filament_id[len(FILAMENT_ID_PREFIX):])
    except ValueError:
        return None


def choose_spool(spools: list[dict], colour: str | None = None) -> dict | None:
    """Pick the spool a print of this filament most likely runs on.

    With a slot colour, spools whose filament has exactly that colour are preferred, so a profile
    shared by several colours finds the right one.

    Non-archived spools with filament left (or unknown weight) come first. Among them the most
    recently used one wins, since that is the spool on the printer; spools never used come after,
    the one with the least filament left first, so opened spools get finished before new ones.
    """
    candidates = [s for s in spools if not s.get("archived")]
    if not candidates:
        return None
    matching = [s for s in candidates if same_colour((s.get("filament") or {}).get("color_hex"), colour)]
    candidates = matching or candidates

    def remaining(spool: dict) -> float:
        value = spool.get("remaining_weight")
        return float(value) if isinstance(value, (int, float)) else float("inf")

    pool = [s for s in candidates if remaining(s) > 0] or candidates
    used = [s for s in pool if s.get("last_used")]
    if used:
        # ISO 8601 timestamps from Spoolman sort chronologically as text.
        return max(used, key=lambda s: (str(s["last_used"]), -remaining(s)))
    return min(pool, key=lambda s: (remaining(s), int(s.get("id", 0))))


def spools_for_tools(filament_ids: list[str], spools: list[dict],
                     colours: list[str] | None = None, pins: dict | None = None) -> dict[int, int]:
    """Tool index -> spool id, for every tool whose profile is a Spoolman filament profile.

    A profile's filament_id names its lead filament; every filament sharing that profile
    (same orca_profile) offers its spools. A spool picked in Choose Spool for a slot wins while
    that slot still holds the profile it was picked for.
    """
    pinned = pinned_spools(pins or {}, filament_ids, spools)
    filaments = {int(f["id"]): f for f in ((s.get("filament") or {}) for s in spools) if "id" in f}
    by_group: dict[str, list[dict]] = {}
    for spool in spools:
        filament = spool.get("filament") or {}
        if "id" in filament:
            by_group.setdefault(group_key(filament), []).append(spool)
    chosen = {}
    for tool, filament_id in enumerate(filament_ids):
        fid = spoolman_filament_id(filament_id)
        if fid is None:
            continue
        key = group_key(filaments[fid]) if fid in filaments else str(fid)
        colour = colours[tool] if colours and tool < len(colours) else None
        if tool in pinned:
            chosen[tool] = pinned[tool]
            continue
        spool = choose_spool(by_group.get(key, []), colour)
        if spool is not None:
            chosen[tool] = int(spool["id"])
    return chosen


def pinned_spools(pins: dict, filament_ids: list[str], spools: list[dict]) -> dict[int, int]:
    """Tool index -> spool id picked in Choose Spool, for slots that still hold the picked profile.

    pins is {"<slot, 1-based>": {"spool": id, "filament_id": "SPOOLMAN_<n>"}}. A pin is dropped
    when the slot now holds another profile or the spool was archived.
    """
    live = {int(s["id"]) for s in spools if "id" in s and not s.get("archived")}
    chosen = {}
    for slot, pin in pins.items():
        try:
            tool, spool_id = int(slot) - 1, int(pin.get("spool"))
        except (TypeError, ValueError, AttributeError):
            continue
        if 0 <= tool < len(filament_ids) and pin.get("filament_id") == filament_ids[tool] and spool_id in live:
            chosen[tool] = spool_id
    return chosen


def spool_choices(spools: list[dict]) -> list[dict]:
    """The spools Choose Spool lists, most recently used first, each with the profile it prints with."""
    filaments = {int(f["id"]): f for f in ((s.get("filament") or {}) for s in spools) if "id" in f}
    profiles = {key: (group_profile_name(members), f"{FILAMENT_ID_PREFIX}{int(members[0]['id'])}")
                for key, members in group_filaments(filaments).items()}
    rows = []
    for spool in spools:
        filament = spool.get("filament") or {}
        if "id" not in filament or spool.get("archived"):
            continue
        profile, filament_id = profiles[group_key(filament)]
        colour = str(filament.get("color_hex") or "").lstrip("#")[:6].upper()
        remaining = spool.get("remaining_weight")
        rows.append({
            "id": int(spool["id"]),
            "vendor": str((filament.get("vendor") or {}).get("name") or ""),
            "name": str(filament.get("name") or ""),
            "material": str(filament.get("material") or ""),
            "colour": f"#{colour}" if len(colour) == 6 else "",
            "last_used": str(spool.get("last_used") or ""),
            "remaining": float(remaining) if isinstance(remaining, (int, float)) else None,
            "weight": spool.get("initial_weight") or filament.get("weight"),
            "profile": profile,
            "filament_id": filament_id,
        })
    # ISO 8601 timestamps sort chronologically as text; never-used spools go last, by id.
    used = sorted((r for r in rows if r["last_used"]), key=lambda r: r["last_used"], reverse=True)
    return used + sorted((r for r in rows if not r["last_used"]), key=lambda r: r["id"])


def clean_macro(macro: str) -> str:
    """One G-code line containing {id}; anything else falls back to the default."""
    macro = macro.strip().splitlines()[0].strip() if macro.strip() else ""
    return macro if "{id}" in macro else DEFAULT_MACRO


def macro_line(macro: str, spool_id: int) -> str:
    return macro.replace("{id}", str(int(spool_id)))


def inject_active_spool(lines: list[str], tool_spools: dict[int, int], macro: str) -> tuple[list[str], list[tuple[int, int]]]:
    """Insert the macro wherever a filament starts printing.

    That is right after the first `; filament start gcode` and after every tool change, so the
    printer switches the active Spoolman spool before the filament extrudes. Without either
    marker the first filament's command goes before the first layer. Returns the new lines and
    the (tool, spool id) pairs inserted; G-code that already carries the block is left alone.
    """
    if not tool_spools or any(MARK_BEGIN in line for line in lines):
        return lines, []
    newline = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"

    def block(tool: int) -> str:
        return f"{MARK_BEGIN}{newline}{macro_line(macro, tool_spools[tool])}{newline}{MARK_END}{newline}"

    out: list[str] = []
    inserted: list[tuple[int, int]] = []
    started = False
    for line in lines:
        out.append(line)
        stripped = line.strip()
        if stripped == "; filament start gcode" and not started:
            started = True
            if 0 in tool_spools:
                out.append(block(0))
                inserted.append((0, tool_spools[0]))
            continue
        match = TOOL_CHANGE_RE.match(stripped)
        if match:
            started = True
            tool = int(match.group(1))
            if tool in tool_spools:
                out.append(block(tool))
                inserted.append((tool, tool_spools[tool]))
    if not started and 0 in tool_spools:
        for index, line in enumerate(out):
            if line.startswith(";LAYER_CHANGE"):
                out.insert(index, block(0))
                inserted.append((0, tool_spools[0]))
                break
    return out, inserted


def set_active_spool_in_file(path: Path, spoolman: Spoolman, macro: str, filament_ids: list[str] | None = None,
                             colours: list[str] | None = None, pins: dict | None = None) -> list[tuple[int, int]]:
    """Add the active-spool macro to an exported G-code file in place."""
    # newline="" keeps the file's line endings as they are.
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as fh:
        lines = fh.read().splitlines(keepends=True)
    ids = filament_ids or filament_ids_in_gcode(lines)
    if not any(spoolman_filament_id(i) is not None for i in ids):
        return []
    colours = colours or config_list_in_gcode(lines, FILAMENT_COLOUR_RE)
    tool_spools = spools_for_tools(ids, spoolman.active_spools(), colours, pins)
    lines, inserted = inject_active_spool(lines, tool_spools, macro)
    if inserted:
        tmp = path.with_name(path.name + ".spoolman.tmp")
        with open(tmp, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
            fh.writelines(lines)
        tmp.replace(path)
    return inserted


# --- OrcaSlicer glue -----------------------------------------------------------------------------

class Runtime:
    """Process-wide plugin state: storage paths, settings, and one sync at a time."""

    lock = threading.Lock()
    storage: Path | None = None

    @classmethod
    def init_storage(cls) -> None:
        if cls.storage is None:
            cls.storage = Path(orca.host.plugin.storage())

    @classmethod
    def settings(cls) -> dict:
        data = read_json(cls.storage / "settings.json") if cls.storage else None
        return {**DEFAULT_SETTINGS, **(data or {})}

    @classmethod
    def save_settings(cls, settings: dict) -> None:
        write_json(cls.storage / "settings.json", {**DEFAULT_SETTINGS, **settings})

    @classmethod
    def pins(cls) -> dict:
        """Spools picked in Choose Spool, by 1-based filament slot."""
        data = read_json(cls.storage / "pins.json") if cls.storage else None
        return data if isinstance(data, dict) else {}

    @classmethod
    def save_pin(cls, slot: int, spool_id: int, filament_id: str) -> None:
        write_json(cls.storage / "pins.json",
                   {**cls.pins(), str(int(slot)): {"spool": int(spool_id), "filament_id": filament_id}})

    @classmethod
    def profile_dir(cls) -> Path:
        """The user filament profile folder OrcaSlicer reads (per logged-in user, or "default")."""
        bundle = orca.host.preset_bundle()
        for collection, subdir in ((bundle.filaments, None), (bundle.printers, "filament"),
                                   (bundle.prints, "filament")):
            for name in collection.preset_names():
                preset = collection.find_preset(name)
                if preset is not None and preset.is_user() and preset.file:
                    folder = Path(preset.file).parent
                    return folder if subdir is None else folder.parent / subdir
        # storage is <data_dir>/orca_plugins/plugin_data/<plugin>
        return cls.storage.parents[2] / "user" / "default" / "filament"

    @classmethod
    def syncer(cls) -> Syncer:
        url = cls.settings()["spoolman_url"]
        if not url:
            raise SpoolmanError("Set the Spoolman address in Spoolman Filaments: Settings first.")
        return Syncer(Spoolman(url), host_catalog(), cls.profile_dir(), cls.storage / "state.json",
                      delete_live=delete_from_orca)


def show(text: str, icon: str = "info") -> None:
    try:
        orca.host.ui.message(text, title=PLUGIN_NAME, icon=icon)
    except Exception as exc:  # never let a message box failure break a sync
        log(f"message failed: {exc}: {text}")


def run_sync(automatic: bool) -> None:
    def work():
        if not Runtime.lock.acquire(blocking=False):
            return
        try:
            report = Runtime.syncer().sync()
            log(report.summary())
            load_into_orca(report)
            if report.restart_needed and not live_reload_available():
                report.restart_hint = LIVE_RELOAD_NOTE
            if not automatic or report.changed or report.errors:
                show(report.summary(), icon="warning" if report.errors else "info")
        except Exception as exc:
            log(f"sync failed: {exc}")
            if not automatic or not isinstance(exc, SpoolmanError):
                show(f"Sync failed:\n{exc}", icon="error")
        finally:
            Runtime.lock.release()

    threading.Thread(target=work, daemon=True).start()


LIVE_RELOAD_NOTE = ("Loading synced profiles without a restart needs an OrcaSlicer build newer than 2.5.3 "
                    "(a nightly build for now). On this version, restart OrcaSlicer after a sync that adds or "
                    "removes profiles.")


def live_reload_available() -> bool:
    """True when this OrcaSlicer lets plugins call its preset commands (orca.host.tools)."""
    tools = getattr(getattr(orca, "host", None), "tools", None)
    return callable(getattr(tools, "call", None))


def call_tool(name: str, args: dict) -> Any:
    """Run an OrcaSlicer command and wait for it, if it outlives its reply."""
    result = orca.host.tools.call(name, args)
    if isinstance(result, dict) and result.get("status") == "running" and result.get("job"):
        result = orca.host.tools.call("app_wait", {"for": "job", "job": result["job"]})
    if isinstance(result, dict) and result.get("status") == "blocked_by_dialog":
        raise SpoolmanError(f"{name} is waiting for a dialog")
    if isinstance(result, dict) and (result.get("isError") or result.get("status") == "error"):
        raise SpoolmanError(f"{name} failed: {result.get('error') or result.get('message') or result}")
    return result


def load_into_orca(report: Report) -> None:
    """Load new and updated profiles into the running OrcaSlicer, so no restart is needed.

    Uses OrcaSlicer's own Import Configs (preset_import), which also uploads them to the Orca
    cloud. The import reads a copy in the plugin's storage: importing the file OrcaSlicer would
    write to would have it read and overwrite the same file. Anything that fails to load waits for
    the next start.
    """
    if not live_reload_available():
        return
    staging = Runtime.storage / "import"
    staging.mkdir(parents=True, exist_ok=True)
    for name in report.created + report.updated:
        try:
            source = profile_path(Runtime.profile_dir(), name)
            copy = staging / source.name
            copy.write_bytes(source.read_bytes())
            try:
                call_tool("preset_import", {"path": str(copy), "on_conflict": "overwrite"})
            finally:
                copy.unlink(missing_ok=True)
            report.loaded.append(name)
        except Exception as exc:  # tools not allowed, a dialog in the way...
            log(f"could not load {name!r} now, it loads at the next start: {exc}")


def delete_from_orca(name: str) -> bool:
    """Delete a profile through OrcaSlicer, so it leaves the running app and the Orca cloud now."""
    if not live_reload_available():
        return False
    try:
        call_tool("preset_delete", {"type": "filament", "name": name})
        return True
    except Exception as exc:
        log(f"could not delete {name!r} now, it goes at the next start: {exc}")
        return False


def run_push(preset_name: str) -> None:
    with Runtime.lock:
        try:
            report = Runtime.syncer().push_saved(preset_name)
            if report.pushed:
                log("saved to Spoolman: " + "; ".join(report.pushed))
        except Exception as exc:
            log(f"saving {preset_name!r} to Spoolman failed: {exc}")
            show(f"Could not save {preset_name} to Spoolman:\n{exc}\n\n"
                 "It will be retried on the next sync.", icon="warning")


def event_name(event: Any) -> str:
    name = getattr(event, "name", None)
    return str(name) if name else str(event).rsplit(".", 1)[-1]


SETTINGS_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><style>
:root { color-scheme: light dark; --bg:#ffffff; --fg:#1f2328; --muted:#59636e; --line:#d0d7de;
  --accent:#009688; --ok:#1a7f37; --bad:#cf222e; }
@media (prefers-color-scheme: dark) { :root { --bg:#2d2d31; --fg:#e6e6e6; --muted:#a0a4ab;
  --line:#4a4d52; --ok:#3fb950; --bad:#f85149; } }
body { margin:0; padding:20px 24px; background:var(--bg); color:var(--fg);
  font:14px/1.45 system-ui, sans-serif; }
h1 { font-size:18px; margin:0 0 4px; } p { color:var(--muted); margin:0 0 16px; }
p.hint { margin:6px 0 0; font-size:12px; }
p.note { margin:14px 0 0; font-size:12px; padding:8px 10px; border:1px solid var(--line); border-radius:6px; }
label { display:block; font-weight:600; margin:14px 0 6px; }
input[type=text] { width:100%; box-sizing:border-box; padding:8px 10px; border:1px solid var(--line);
  border-radius:6px; background:transparent; color:inherit; font:inherit; }
.check { display:flex; gap:8px; align-items:center; font-weight:400; }
.row { display:flex; gap:8px; margin-top:20px; }
button { padding:8px 14px; border-radius:6px; border:1px solid var(--line); background:transparent;
  color:inherit; font:inherit; cursor:pointer; }
button.primary { background:var(--accent); border-color:var(--accent); color:#fff; }
#status { margin-top:14px; min-height:1.4em; } .ok { color:var(--ok); } .bad { color:var(--bad); }
</style></head><body>
<h1>Spoolman Filaments</h1>
<p>One filament profile per Spoolman filament, kept in sync both ways.</p>
<label for="url">Spoolman address</label>
<input id="url" type="text" placeholder="http://192.168.1.50:7912" value="__URL__">
<label class="check"><input id="startup" type="checkbox" __STARTUP__> Sync when OrcaSlicer starts</label>
<label class="check"><input id="active" type="checkbox" __ACTIVE__> Set the active Spoolman spool in sliced G-code</label>
<label for="macro">Active spool command</label>
<input id="macro" type="text" placeholder="__DEFAULT_MACRO__" value="__MACRO__">
<p class="hint">Needs <b>Spoolman active spool</b> selected in the print settings under Others &gt;
Slicing Pipeline Plugin. <code>{id}</code> becomes the spool id.</p>
__LIVE_NOTE__
<div class="row">
  <button class="primary" id="save">Save and sync</button>
  <button id="test">Test connection</button>
</div>
<div id="status"></div>
<script>
const $ = (id) => document.getElementById(id);
const send = (action) => window.orca.postMessage({action, url: $("url").value, sync_on_startup: $("startup").checked,
  set_active_spool: $("active").checked, active_spool_macro: $("macro").value});
function status(text, ok) { const s = $("status"); s.textContent = text; s.className = ok ? "ok" : "bad"; }
$("test").onclick = () => { status("Connecting…", true); send("test"); };
$("save").onclick = () => send("save");
window.orca.onMessage((msg) => { if (msg && msg.action === "status") status(msg.text, msg.ok); });
</script></body></html>"""


def open_settings_window() -> None:
    settings = Runtime.settings()
    html = (SETTINGS_HTML.replace("__URL__", escape(settings["spoolman_url"], quote=True))
            .replace("__STARTUP__", "checked" if settings["sync_on_startup"] else "")
            .replace("__ACTIVE__", "checked" if settings["set_active_spool"] else "")
            .replace("__DEFAULT_MACRO__", escape(DEFAULT_MACRO, quote=True))
            .replace("__MACRO__", escape(settings["active_spool_macro"], quote=True))
            .replace("__LIVE_NOTE__", "" if live_reload_available()
                     else f'<p class="note">{escape(LIVE_RELOAD_NOTE)}</p>'))
    window = None

    def on_message(data):
        data = data if isinstance(data, dict) else {}
        url = normalize_url(str(data.get("url", "")))
        if data.get("action") == "test":
            def test():
                try:
                    count = len(Spoolman(url).active_filaments())
                    window.post({"action": "status", "ok": True,
                                 "text": f"Connected: {count} filament(s) with active spools."})
                except Exception as exc:
                    window.post({"action": "status", "ok": False, "text": str(exc)})
            threading.Thread(target=test, daemon=True).start()
        elif data.get("action") == "save":
            if not url:
                window.post({"action": "status", "ok": False, "text": "Enter the Spoolman address."})
                return
            macro = clean_macro(str(data.get("active_spool_macro", "")))
            Runtime.save_settings({"spoolman_url": url, "sync_on_startup": bool(data.get("sync_on_startup")),
                                   "set_active_spool": bool(data.get("set_active_spool")),
                                   "active_spool_macro": macro})
            window.close()
            run_sync(automatic=False)

    window = orca.host.ui.create_window(html=html, title=f"{PLUGIN_NAME} Settings", width=560,
                                        height=500 if live_reload_available() else 580,
                                        on_message=on_message)


CHOOSE_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><style>
:root { color-scheme: light dark; --bg:#ffffff; --fg:#1f2328; --muted:#59636e; --line:#d0d7de;
  --hover:#f3f4f6; --accent:#009688; --ok:#1a7f37; --bad:#cf222e; }
@media (prefers-color-scheme: dark) { :root { --bg:#2d2d31; --fg:#e6e6e6; --muted:#a0a4ab;
  --line:#4a4d52; --hover:#38383d; --ok:#3fb950; --bad:#f85149; } }
body { margin:0; background:var(--bg); color:var(--fg); font:14px/1.4 system-ui, sans-serif;
  display:flex; flex-direction:column; height:100vh; }
header { display:flex; gap:10px; align-items:center; padding:14px 18px 10px; }
header input { flex:1; padding:7px 10px; border:1px solid var(--line); border-radius:6px;
  background:transparent; color:inherit; font:inherit; }
header select { padding:6px 8px; border:1px solid var(--line); border-radius:6px; background:var(--bg);
  color:inherit; font:inherit; }
main { flex:1; overflow:auto; padding:0 8px; }
header button { padding:6px 10px; border:1px solid var(--line); border-radius:6px; background:transparent;
  color:inherit; font:inherit; cursor:pointer; }
.meta { display:none; }
@media (max-width: 560px) {
  header { padding:10px 10px 8px; gap:6px; } main { padding:0 2px; }
  th { display:none; } .wide { display:none; } .meta { display:block; }
  td { padding:7px 6px; } .dot { width:22px; height:22px; }
}
table { width:100%; border-collapse:collapse; }
th { position:sticky; top:0; background:var(--bg); text-align:left; font-size:12px; color:var(--muted);
  font-weight:600; padding:6px 10px; border-bottom:1px solid var(--line); }
td { padding:8px 10px; border-bottom:1px solid var(--line); vertical-align:middle; }
tr.spool { cursor:pointer; } tr.spool:hover td { background:var(--hover); }
tr.empty td { opacity:.55; }
.dot { width:26px; height:26px; border-radius:50%; border:1px solid var(--line); }
.sub { color:var(--muted); font-size:12px; } .num { text-align:right; white-space:nowrap; }
.pin { color:var(--accent); font-size:12px; font-weight:600; }
footer { padding:10px 18px; min-height:1.4em; border-top:1px solid var(--line); }
.ok { color:var(--ok); } .bad { color:var(--bad); }
</style></head><body>
<header><input id="q" type="search" placeholder="Search" autofocus>
<select id="slot" hidden></select><button id="reload" title="Reload">⟳</button></header>
<main><table><thead><tr><th></th><th>Filament</th><th class="wide">Material</th><th class="wide">Profile</th>
<th class="num wide">Last used</th><th class="num">Weight</th></tr></thead><tbody id="rows">
<tr><td colspan="6" class="sub">Loading spools…</td></tr></tbody></table></main>
<footer id="status"></footer>
<script>
const $ = (id) => document.getElementById(id);
let data = {spools: [], slots: [{slot: 1}], pins: {}};
const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function status(text, ok) { const s = $("status"); s.textContent = text; s.className = ok ? "ok" : "bad"; }
function kg(g) { return g >= 1000 ? (g / 1000).toFixed(g % 1000 ? 1 : 0) + "kg" : Math.round(g) + "g"; }
function when(iso) {
  if (!iso) return "Never";
  const d = new Date(iso), days = Math.floor((Date.now() - d) / 864e5);
  return days < 1 ? "Today" : days < 2 ? "Yesterday" : days < 30 ? days + " days ago" : d.toLocaleDateString();
}
function render() {
  const q = $("q").value.trim().toLowerCase();
  const pinned = {}; for (const [slot, pin] of Object.entries(data.pins || {})) pinned[pin.spool] = slot;
  const rows = data.spools.filter((s) => !q ||
    `#${s.id} ${s.vendor} ${s.name} ${s.material} ${s.profile}`.toLowerCase().includes(q));
  $("rows").innerHTML = rows.map((s) => `<tr class="spool${s.remaining !== null && s.remaining <= 0 ? " empty" : ""}" data-id="${s.id}">
    <td><div class="dot" style="background:${esc(s.colour || "transparent")}"></div></td>
    <td><div class="sub">#${s.id} | ${esc(s.vendor)}</div>${esc(s.name)}
      ${pinned[s.id] ? `<span class="pin">● slot ${esc(pinned[s.id])}</span>` : ""}
    <div class="sub meta">${esc(s.material)} · ${esc(when(s.last_used))}</div></td>
    <td class="wide">${esc(s.material)}</td><td class="sub wide">${esc(s.profile)}</td>
    <td class="num wide">${esc(when(s.last_used))}</td>
    <td class="num">${s.remaining === null ? "?" : Math.round(s.remaining) + "g"}${s.weight ? ` <span class="sub">/ ${kg(s.weight)}</span>` : ""}</td></tr>`).join("")
    || `<tr><td colspan="6" class="sub">No spools.</td></tr>`;
}
$("rows").onclick = (e) => {
  const tr = e.target.closest("tr.spool"); if (!tr) return;
  status("Selecting…", true);
  window.orca.postMessage({action: "pick", spool: Number(tr.dataset.id), slot: Number($("slot").value || 1)});
};
$("q").oninput = render;
$("reload").onclick = () => { status("", true); window.orca.postMessage({action: "ready"}); };
// The slot may have been changed in the sidebar meanwhile: refresh when the pointer comes back.
let last = Date.now();
document.addEventListener("mouseenter", () => {
  if (Date.now() - last > 3000) { last = Date.now(); window.orca.postMessage({action: "ready"}); }
});
window.orca.onMessage((msg) => {
  if (!msg) return;
  if (msg.action === "data") {
    data = msg;
    const sel = $("slot"), keep = sel.value;
    sel.innerHTML = data.slots.map((s) => `<option value="${s.slot}">Slot ${s.slot}${s.preset ? ": " + esc(s.preset) : ""}</option>`).join("");
    if (keep) sel.value = keep;
    sel.hidden = data.slots.length < 2;
    render();
  }
  if (msg.action === "status") status(msg.text, msg.ok);
});
window.orca.postMessage({action: "ready"});
</script></body></html>"""


def filament_slots() -> list[dict]:
    """The physical filament slots, 1-based, with their profile; one slot when the app can't say."""
    try:
        listed = call_tool("filament_list", {}) if live_reload_available() else {}
        slots = [{"slot": int(row["filament_slot"]), "preset": str(row.get("preset") or "")}
                 for row in (listed or {}).get("filaments", []) if not row.get("mixed")]
        return slots or [{"slot": 1}]
    except Exception as exc:
        log(f"filament_list failed: {exc}")
        return [{"slot": 1}]


def pick_spool(choice: dict, slot: int) -> str:
    """Put the spool's profile and colour into the slot and pin the spool for the active-spool step."""
    if live_reload_available():
        call_tool("preset_select", {"type": "filament", "name": choice["profile"], "filament_slot": slot})
        if choice["colour"]:
            try:
                call_tool("filament_set_colour", {"filament_slot": slot, "colour": choice["colour"]})
            except Exception as exc:  # the profile is in; a colour that didn't stick is cosmetic
                log(f"slot colour not set: {exc}")
        done = f"Slot {slot}: spool #{choice['id']} {choice['vendor']} {choice['name']}"
    else:
        done = (f"Spool #{choice['id']} pinned to slot {slot}. Select {choice['profile']} in that slot; "
                "this OrcaSlicer can't do it for the plugin (it needs a newer build).")
    Runtime.save_pin(slot, choice["id"], choice["filament_id"])
    return done


class SpoolPanel:
    """The Spools panel docked beside the 3D view; one per app run.

    OrcaSlicer runs a plugin's preset commands only on a Script worker or a thread it starts, so
    the panel's work queue is served by a worker started from execute(). A panel opened at
    startup (on_load) has a worker that can read Spoolman but not switch the slot until the
    user runs Spools once; that run hands the queue to a worker that can.
    """
    handle: Any = None
    jobs: "queue.Queue | None" = None
    generation = 0
    can_select = False
    reload: Any = None


def start_panel_worker(can_select: bool) -> None:
    SpoolPanel.generation += 1
    SpoolPanel.can_select = can_select
    generation, jobs = SpoolPanel.generation, SpoolPanel.jobs

    def worker():
        while True:
            job = jobs.get()
            if job is None:
                return
            if generation != SpoolPanel.generation:
                jobs.put(job)  # a newer worker took over
                return
            job()

    threading.Thread(target=worker, daemon=True).start()


def open_spool_panel(can_select: bool) -> None:
    """Show the docked Spools panel, opening it if needed. Call from execute (can_select) or on_load."""
    if SpoolPanel.handle is not None:
        try:
            if SpoolPanel.handle.is_open():
                if can_select and not SpoolPanel.can_select:
                    start_panel_worker(True)
                SpoolPanel.handle.show()
                SpoolPanel.jobs.put(SpoolPanel.reload)
                return
        except Exception:
            pass
    SpoolPanel.jobs = queue.Queue()
    SpoolPanel.handle = open_choose_window(docked=True, jobs=SpoolPanel.jobs)
    start_panel_worker(can_select)


def open_choose_window(docked: bool = False, jobs: "queue.Queue | None" = None) -> Any:
    settings = Runtime.settings()
    if not settings["spoolman_url"]:
        open_settings_window()
        return None
    choices: dict[int, dict] = {}
    window = None
    # Window callbacks run on the UI thread without the plugin's identity, and threads they start
    # inherit none, so they can't call orca.host.tools. This worker is started from execute(),
    # which has it; the callbacks only queue work for it.
    own_worker = jobs is None
    jobs = jobs if jobs is not None else queue.Queue()

    def worker():
        while True:
            try:
                job = jobs.get(timeout=None if docked else 1800)
            except queue.Empty:
                return
            if job is None:
                return
            job()

    def load():
        try:
            rows = spool_choices(Spoolman(settings["spoolman_url"]).active_spools())
            choices.clear()
            choices.update({row["id"]: row for row in rows})
            window.post({"action": "data", "spools": rows, "slots": filament_slots(), "pins": Runtime.pins()})
        except Exception as exc:
            window.post({"action": "status", "ok": False, "text": str(exc)})

    def pick(spool_id: int, slot: int):
        try:
            choice = choices.get(spool_id)
            if choice is None:
                raise SpoolmanError(f"Spool #{spool_id} is gone; reopen Choose Spool.")
            window.post({"action": "status", "ok": True, "text": pick_spool(choice, slot)})
            if docked:
                load()
                window.post({"action": "status", "ok": True, "text": f"Slot {slot}: #{choice['id']} {choice['name']}"})
            else:
                time.sleep(0.8)
                window.close()
        except Exception as exc:
            text = str(exc)
            if "Script worker" in text or "needs a plugin or a script" in text:
                text = ("OrcaSlicer lets a plugin switch the slot only after you start it: run Spools once "
                        "(File > Plugins > Spoolman Filaments > Spools). The spool is pinned already.")
                try:
                    Runtime.save_pin(slot, choices[spool_id]["id"], choices[spool_id]["filament_id"])
                    load()
                except Exception:
                    pass
            elif "waiting for a dialog" in text:
                text = "OrcaSlicer is asking about unsaved filament changes; answer it, then pick the spool again."
            window.post({"action": "status", "ok": False, "text": text})

    def on_message(data):
        data = data if isinstance(data, dict) else {}
        if data.get("action") == "ready":
            jobs.put(load)
        elif data.get("action") == "pick":
            try:
                spool_id, slot = int(data.get("spool")), max(1, int(data.get("slot") or 1))
            except (TypeError, ValueError):
                return
            jobs.put(lambda: pick(spool_id, slot))

    if own_worker:
        threading.Thread(target=worker, daemon=True).start()
    if docked:
        SpoolPanel.reload = load
        window = orca.host.ui.create_dock_panel(html=CHOOSE_HTML, title="Spools", width=330, height=640,
                                                on_message=on_message, on_close=lambda *_: jobs.put(None),
                                                dock="left")
    else:
        window = orca.host.ui.create_window(html=CHOOSE_HTML, title="Choose Spool", width=820, height=600,
                                            on_message=on_message, on_close=lambda *_: jobs.put(None))
    return window


if orca is not None:
    class ChooseSpoolCapability(orca.script.ScriptPluginCapabilityBase):
        def get_name(self):
            return "Spools"

        def on_load(self):
            Runtime.init_storage()
            if Runtime.settings()["spoolman_url"] and Runtime.settings()["spool_panel"]:
                try:
                    open_spool_panel(can_select=False)
                except Exception as exc:  # builds without docked panels: the action still works
                    log(f"Spools panel not opened: {exc}")

        def execute(self):
            Runtime.init_storage()
            if hasattr(orca.host.ui, "create_dock_panel"):
                open_spool_panel(can_select=True)
            else:
                open_choose_window()
            return orca.ExecutionResult.success("Spools opened")

    class SyncCapability(orca.script.ScriptPluginCapabilityBase):
        def get_name(self):
            return "Sync Spoolman Filaments"

        def on_load(self):
            Runtime.init_storage()
            settings = Runtime.settings()
            if settings["spoolman_url"] and settings["sync_on_startup"]:
                # Give OrcaSlicer time to finish loading its profiles first.
                timer = threading.Timer(5.0, run_sync, kwargs={"automatic": True})
                timer.daemon = True
                timer.start()

        def on_lifecycle_event(self, event, context):
            # May run on a worker thread: only schedule the work here.
            if event_name(event) != "PresetSaved":
                return
            name = str(getattr(context, "name", "") or "")
            if name.endswith("]") and "[Spoolman" in name:
                timer = threading.Timer(1.0, run_push, args=(name,))
                timer.daemon = True
                timer.start()

        def execute(self):
            Runtime.init_storage()
            run_sync(automatic=False)
            return orca.ExecutionResult.success("Spoolman sync started")

    class SettingsCapability(orca.script.ScriptPluginCapabilityBase):
        def get_name(self):
            return "Spoolman Filaments Settings"

        def on_load(self):
            Runtime.init_storage()
            if not Runtime.settings()["spoolman_url"]:
                open_settings_window()

        def execute(self):
            Runtime.init_storage()
            open_settings_window()
            return orca.ExecutionResult.success("Settings opened")

    class ActiveSpoolCapability(orca.slicing.SlicingPipelineCapabilityBase):
        """Adds SET_ACTIVE_SPOOL for the spool of each Spoolman filament profile used in the print."""

        def get_name(self):
            return "Spoolman active spool"

        def execute(self, ctx):
            if ctx.step != orca.slicing.Step.psGCodePostProcess or not ctx.gcode_path:
                return orca.ExecutionResult.success()
            Runtime.init_storage()
            settings = Runtime.settings()
            if not settings["set_active_spool"] or not settings["spoolman_url"]:
                return orca.ExecutionResult.skipped("setting the active spool is off")
            try:
                ids = parse_filament_ids(ctx.config_value("filament_ids"))
                colours = parse_filament_ids(ctx.config_value("filament_colour"))
            except Exception:  # older builds: read the config block in the G-code instead
                ids, colours = [], []
            try:
                inserted = set_active_spool_in_file(Path(ctx.gcode_path), Spoolman(settings["spoolman_url"], timeout=5),
                                                    clean_macro(settings["active_spool_macro"]), ids, colours,
                                                    Runtime.pins())
            except SpoolmanError as exc:
                # Never block an export because Spoolman is down; the print just isn't tracked.
                log(f"active spool not set: {exc}")
                return orca.ExecutionResult.skipped(f"active spool not set: {exc}")
            if not inserted:
                return orca.ExecutionResult.skipped("no Spoolman filament profile with an active spool")
            summary = ", ".join(f"T{tool}: spool {spool}" for tool, spool in inserted)
            log(f"active spool set in {Path(ctx.gcode_path).name}: {summary}")
            return orca.ExecutionResult.success(f"Active spool set ({summary})")

    @orca.plugin
    class SpoolmanFilamentsPlugin(orca.base):
        def register_capabilities(self):
            # Syncs and saves run on background threads. Without the grant, starting the startup
            # sync timer from on_load (a worker thread) raises PermissionError and the load fails.
            # tools: preset_import/preset_delete apply a sync to the running app. Builds without
            # the tools permission (or orca.host.tools) fall back to "restart OrcaSlicer".
            try:
                orca.request_permissions(threading=True, tools=True)
            except TypeError:
                orca.request_permissions(threading=True)
            orca.register_capability(ChooseSpoolCapability)
            orca.register_capability(SyncCapability)
            orca.register_capability(SettingsCapability)
            orca.register_capability(ActiveSpoolCapability)
