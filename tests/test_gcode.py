"""Booking prints to spools: the active spool in G-code and the slicer's estimate."""

import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from spoolman_for_orcaslicer.config import DEFAULT_MACRO
from spoolman_for_orcaslicer.gcode import (
    BLOCK_BEGIN,
    BLOCK_END,
    FILAMENT_IDS,
    add_active_spool,
    add_active_spool_to_file,
    book_estimate,
    clean_macro,
    filament_of_preset,
    grams_by_tool,
    likeliest_spool,
    option_in_gcode,
    split_list,
    spools_by_tool,
)

from .helpers import GCODE, FakeSpoolman, filament, spool


class ChooseSpool(unittest.TestCase):
    def test_most_recently_used_wins(self):
        spools = [
            spool(1, 3, last_used="2026-11-01T10:00:00"),
            spool(2, 3, last_used="2026-12-01T10:00:00"),
            spool(3, 3),
        ]
        self.assertEqual(likeliest_spool(spools)["id"], 2)

    def test_empty_and_archived_spools_skipped(self):
        spools = [
            spool(1, 3, remaining=0, last_used="2026-12-10T10:00:00"),
            spool(2, 3, archived=True, last_used="2026-12-11T10:00:00"),
            spool(3, 3, last_used="2026-12-01T10:00:00"),
        ]
        self.assertEqual(likeliest_spool(spools)["id"], 3)

    def test_unused_spools_least_remaining_first(self):
        self.assertEqual(likeliest_spool([spool(1, 3, 1000), spool(2, 3, 250), spool(3, 3, None)])["id"], 2)

    def test_all_empty_still_picks_one(self):
        self.assertEqual(likeliest_spool([spool(4, 3, 0)])["id"], 4)

    def test_none(self):
        self.assertIsNone(likeliest_spool([spool(1, 3, archived=True)]))


class ActiveSpool(unittest.TestCase):
    def test_filament_ids(self):
        self.assertEqual(split_list("SPOOLMAN_3;GFL99"), ["SPOOLMAN_3", "GFL99"])
        self.assertEqual(split_list('["SPOOLMAN_3", "GFL99"]'), ["SPOOLMAN_3", "GFL99"])
        self.assertEqual(split_list(["SPOOLMAN_3"]), ["SPOOLMAN_3"])
        self.assertEqual(option_in_gcode(GCODE.splitlines(), FILAMENT_IDS), ["SPOOLMAN_3", "GFL99"])
        self.assertIsNone(filament_of_preset("GFL99"))
        self.assertIsNone(filament_of_preset("SPOOLMAN_x"))

    def test_tools_map_to_spools_by_filament(self):
        spools = [spool(7, 3), spool(8, 4)]
        self.assertEqual(spools_by_tool(["SPOOLMAN_4", "GFL99", "SPOOLMAN_3"], spools), {0: 8, 2: 7})

    def test_inject_after_filament_start_and_tool_changes(self):
        lines, inserted = add_active_spool(GCODE.splitlines(keepends=True), {0: 7, 1: 9}, DEFAULT_MACRO)
        text = "".join(lines)
        self.assertEqual(inserted, [(0, 7), (1, 9), (0, 7)])
        self.assertIn("; filament start gcode\n; >>> spoolman active spool\nSET_ACTIVE_SPOOL ID=7\n", text)
        self.assertIn("T1\n; >>> spoolman active spool\nSET_ACTIVE_SPOOL ID=9\n", text)

    def test_inject_without_markers_goes_before_first_layer(self):
        lines, inserted = add_active_spool(["G28\n", ";LAYER_CHANGE\n", "G1 Z0.2\n"], {0: 7}, "SPOOL {id}")
        self.assertEqual(
            lines, ["G28\n", BLOCK_BEGIN + "\nSPOOL 7\n" + BLOCK_END + "\n", ";LAYER_CHANGE\n", "G1 Z0.2\n"]
        )
        self.assertEqual(inserted, [(0, 7)])

    def test_inject_is_idempotent(self):
        lines, _ = add_active_spool(GCODE.splitlines(keepends=True), {0: 7}, DEFAULT_MACRO)
        again, inserted = add_active_spool(lines, {0: 7}, DEFAULT_MACRO)
        self.assertEqual(inserted, [])
        self.assertEqual(again, lines)

    def test_crlf_kept(self):
        lines, _ = add_active_spool(["; filament start gcode\r\n", "G1\r\n"], {0: 7}, DEFAULT_MACRO)
        self.assertTrue(all(line.endswith("\r\n") for line in "".join(lines).splitlines(keepends=True)))

    def test_clean_macro(self):
        self.assertEqual(clean_macro("  MY_SPOOL S={id}\nG28"), "MY_SPOOL S={id}")
        self.assertEqual(clean_macro("SET_ACTIVE_SPOOL"), DEFAULT_MACRO)
        self.assertEqual(clean_macro(""), DEFAULT_MACRO)

    def test_file_round_trip(self):
        spoolman = FakeSpoolman([filament(3, "eSUN", "PLA+ white", "PLA")])
        spoolman.data.append(
            {
                "id": 2,
                "archived": False,
                "filament": spoolman.data[0]["filament"],
                "remaining_weight": 800,
                "last_used": "2026-12-11T10:00:00",
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "print.gcode"
            path.write_text(GCODE)
            self.assertEqual(add_active_spool_to_file(path, spoolman, DEFAULT_MACRO), [(0, 2), (0, 2)])
            self.assertIn("SET_ACTIVE_SPOOL ID=2", path.read_text())
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["print.gcode"])

    def test_file_without_spoolman_profiles_untouched(self):
        spoolman = FakeSpoolman([])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "print.gcode"
            path.write_text("; filament start gcode\n; filament_ids = GFL99\n")
            self.assertEqual(add_active_spool_to_file(path, spoolman, DEFAULT_MACRO), [])
            self.assertEqual(spoolman.data, [])


class EstimateBooking(unittest.TestCase):
    """Without Klipper, the slicer's estimate is booked to the spools when the G-code is exported."""

    FOOTER: ClassVar[list[str]] = [
        "; filament used [mm] = 413.32, 120.00\n",
        "; filament used [g] = 1.23, 0.40\n",
        "; total filament used [g] = 1.63\n",
    ]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Path(self.tmp.name) / "booked.json"
        red = filament(7, "JAYO", "Red", "PLA+")
        self.spoolman = FakeSpoolman([])
        self.spoolman.data = [
            {"id": 16, "archived": False, "remaining_weight": 900.0, "filament": red},
            {"id": 17, "archived": False, "remaining_weight": 50.0, "last_used": "2026-12-01", "filament": red},
        ]

    def tearDown(self):
        self.tmp.cleanup()

    def book(self, lines, ids, now=1000.0):
        return book_estimate(lines, self.spoolman, ids, [], self.ledger, now=now)

    def test_grams_per_slot(self):
        self.assertEqual(grams_by_tool(self.FOOTER, 2), {0: 1.23, 1: 0.40})
        self.assertEqual(grams_by_tool(["; filament used [g] = 1.23\n"], 1), {0: 1.23})
        # Only the filaments the print uses, named by the header's 1-based slots.
        self.assertEqual(grams_by_tool(["; filament: 3\n", "; filament used [g] = 2.5\n"], 3), {2: 2.5})
        self.assertEqual(grams_by_tool(["; filament used [g] = 1, 2\n"], 3), {})

    def test_books_each_spool_once(self):
        booked = self.book(["G1 X1\n", *self.FOOTER], ["SPOOLMAN_S16", "SPOOLMAN_7"])
        # Slot 2 is a per-filament preset: the spool used last gets it.
        self.assertEqual(booked, [(0, 16, 1.23), (1, 17, 0.40)])
        self.assertEqual(self.spoolman.uses, [(16, 1.23), (17, 0.4)])
        # Exported to a file, then sent to the printer: the same G-code isn't booked again.
        self.assertEqual(self.book(["G1 X1\n", *self.FOOTER], ["SPOOLMAN_S16", "SPOOLMAN_7"], now=2000.0), [])
        self.assertEqual(len(self.spoolman.uses), 2)

    def test_same_gcode_after_a_week_is_a_new_print(self):
        self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_7"])
        self.assertEqual(len(self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_7"], now=1000.0 + 8 * 86400)), 2)

    def test_other_presets_are_not_booked(self):
        self.assertEqual(self.book(self.FOOTER, ["GFL99", "Generic PLA"]), [])
        self.assertFalse(hasattr(self.spoolman, "uses"))


if __name__ == "__main__":
    unittest.main()
