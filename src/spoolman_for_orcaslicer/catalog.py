"""OrcaSlicer's system filament profiles, and the closest one to a Spoolman filament."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .naming import vendor_of, words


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
