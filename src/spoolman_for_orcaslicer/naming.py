"""Preset names, and which spools and filaments get a preset."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .config import GRAM_STEP, ID_PREFIX, SHARE_FIELD
from .values import decode_extra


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
