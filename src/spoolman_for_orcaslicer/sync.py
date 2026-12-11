"""Syncing Spoolman spools and filaments with OrcaSlicer presets."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .catalog import Catalog
from .config import EXTRA_PREFIX, SYNCED
from .files import read_json, write_json
from .naming import Target, targets_for
from .presets import (
    adopt_stray_presets,
    build_preset,
    edits_in,
    is_ours,
    merge,
    preset_path,
    remove_preset,
    save_preset,
)
from .spoolman import Spoolman, SpoolmanError
from .values import canonical, encode_extra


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
        replaced = adopt_stray_presets(self.folder)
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

        # Presets whose update earlier versions left where OrcaSlicer doesn't look: load them now.
        report.updated += [
            n for n in replaced if n not in report.updated + report.created and n in self.names(new_state)
        ]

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

    @staticmethod
    def names(state: dict) -> set[str]:
        return {entry["name"] for entry in state.values() if entry.get("name") and not entry.get("removed")}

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
