"""Booking a print's filament to its spools: the active spool in G-code, or the slicer's estimate."""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any

from .config import BOOKED_DAYS, DEFAULT_MACRO, ID_PREFIX
from .files import read_json, write_json
from .naming import share_key
from .spoolman import Spoolman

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
