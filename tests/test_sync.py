"""Sync logic tests. Run: python3 -m unittest discover -s tests"""

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import spoolman_filaments as sf  # noqa: E402


def system(name, vendor, material, compatible=True, **config):
    base = {"filament_type": f'"{material}"', "filament_vendor": f'"{vendor}"', "nozzle_temperature": "220",
            "filament_flow_ratio": "0.98", "filament_max_volumetric_speed": "12",
            "filament_start_gcode": '"; Filament gcode\\n"', "compatible_printers": "",
            "filament_retraction_length": "nil",
            "inherits": "", "filament_settings_id": f'"{name}"'}
    base.update(config)
    return sf.SystemFilament(name, vendor, material, compatible), base


CATALOG_ENTRIES = [
    system("Generic PLA @System", "Generic", "PLA"),
    system("Generic PLA @Elegoo Centauri", "Generic", "PLA", filament_max_volumetric_speed="21"),
    system("Generic PLA Matte @System", "Generic", "PLA"),
    system("Generic PETG @System", "Generic", "PETG", nozzle_temperature="245"),
    system("Generic TPU @System", "Generic", "TPU", filament_max_volumetric_speed="3.2"),
    system("SUNLU PLA Matte @System", "SUNLU", "PLA"),
    system("SUNLU PLA+ @System", "SUNLU", "PLA"),
    system("eSUN PLA+ @System", "eSUN", "PLA"),
    system("Elegoo PLA PRO @System", "Elegoo", "PLA"),
    system("Elegoo PLA PRO @Elegoo Giga", "Elegoo", "PLA", compatible=False),
]


def catalog():
    configs = {f.name: c for f, c in CATALOG_ENTRIES}
    return sf.Catalog([f for f, _ in CATALOG_ENTRIES], lambda name: dict(configs[name]))


def filament(fid, vendor, name, material, **extra):
    return {"id": fid, "name": name, "material": material, "vendor": {"name": vendor},
            "color_hex": "FFFFFF", "density": 1.24, "diameter": 1.75, "price": 20.0, "weight": 1000.0,
            "settings_extruder_temp": 215, "settings_bed_temp": 60,
            "extra": {f"orca_{k}": v for k, v in extra.items()}}


class FakeSpoolman(sf.Spoolman):
    """In-memory Spoolman speaking the same API subset."""

    def __init__(self, filaments, fields=None):
        super().__init__("http://spoolman.test")
        self.spools = [{"id": i + 1, "archived": False, "filament": f} for i, f in enumerate(filaments)]
        self.fields = {k: {"key": k, "field_type": "float"} for k in (fields or [])}
        self.patches = []

    def request(self, method, path, body=None):
        if method == "GET" and path.startswith("/api/v1/spool"):
            return copy.deepcopy([s for s in self.spools if not s["archived"]])
        if method == "GET" and path == "/api/v1/field/filament":
            return list(copy.deepcopy(self.fields).values())
        if method == "POST" and path.startswith("/api/v1/field/filament/"):
            key = path.rsplit("/", 1)[1]
            self.fields[key] = {"key": key, **body}
            return self.fields[key]
        if method == "PATCH" and path.startswith("/api/v1/filament/"):
            fid = int(path.rsplit("/", 1)[1])
            self.patches.append((fid, body["extra"]))
            for spool in self.spools:
                if spool["filament"]["id"] == fid:
                    spool["filament"].setdefault("extra", {}).update(body["extra"])
            return {}
        raise AssertionError(f"unexpected {method} {path}")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.profiles = root / "user" / "u1" / "filament"
        self.state = root / "plugin_data" / "state.json"
        self.spoolman = FakeSpoolman([
            filament(1, "SUNLU", "SUNLU pla matte white", "PLA", filament_flow_ratio='"1.0136"'),
            filament(2, "Geeetech", "Geeetech PLA Marble", "PLA"),
            filament(3, "Keleidi", "Keleidi TPU 95A white", "Flexible (TPU)"),
        ])

    def tearDown(self):
        self.tmp.cleanup()

    def syncer(self):
        return sf.Syncer(self.spoolman, catalog(), self.profiles, self.state)

    def profile(self, name):
        return json.loads((self.profiles / f"{name}.json").read_text())


class ParentChoice(unittest.TestCase):
    def parent(self, vendor, name, material):
        return sf.choose_parent(catalog(), {"name": name, "vendor": {"name": vendor}}, material)

    def test_vendor_and_modifier(self):
        self.assertEqual(self.parent("SUNLU", "SUNLU pla matte white", "PLA"), "SUNLU PLA Matte @System")

    def test_compatible_printer_variant_preferred(self):
        self.assertEqual(self.parent("Elegoo", "ELEGOO PLA pro silver", "PLA"), "Elegoo PLA PRO @System")

    def test_generic_fallback_prefers_printer_tuned(self):
        self.assertEqual(self.parent("Geeetech", "Geeetech PLA Marble", "PLA"), "Generic PLA @Elegoo Centauri")

    def test_material_in_parentheses(self):
        self.assertEqual(sf.normalize_material("Flexible (TPU)"), "TPU")
        self.assertEqual(self.parent("Keleidi", "Keleidi TPU 95A", "TPU"), "Generic TPU @System")

    def test_plus_material_falls_back_to_base_type(self):
        self.assertEqual(sf.base_material("PLA+"), "PLA")
        self.assertEqual(sf.base_material("PETG Plus"), "PETG")
        self.assertEqual(sf.base_material("PLA"), "PLA")
        profile, parent = sf.generate(catalog(), filament(8, "eSun", "PLA+ Bone White", "PLA+"), "2.5.0.0")
        self.assertEqual(parent, "eSUN PLA+ @System")
        self.assertEqual(profile["filament_type"], ["PLA"])
        _, parent = sf.generate(catalog(), filament(4, "JAYO", "PLA+ Black", "PLA+"), "2.5.0.0")
        self.assertEqual(parent, "Generic PLA @Elegoo Centauri")

    def test_unknown_material(self):
        self.assertIsNone(self.parent("X", "X Unobtainium", "UNOBTAINIUM"))


class Generate(Base):
    def test_profile_contents(self):
        report = self.syncer().sync()
        self.assertEqual(len(report.created), 3)
        p = self.profile("SUNLU pla matte white [Spoolman 1]")
        self.assertEqual(p["filament_id"], "SPOOLMAN_1")
        self.assertEqual(p["inherits"], "")
        self.assertEqual(p["compatible_printers"], [])
        self.assertEqual(p["filament_flow_ratio"], ["1.0136"])        # orca_ extra wins
        self.assertEqual(p["nozzle_temperature"], ["215"])            # Spoolman field beats parent
        self.assertEqual(p["hot_plate_temp"], ["60"])
        self.assertEqual(p["filament_cost"], ["20"])
        self.assertEqual(p["filament_start_gcode"], '"; Filament gcode\\n"')  # parent value, serialized
        tpu = self.profile("Keleidi TPU 95A white [Spoolman 3]")
        self.assertEqual(tpu["filament_type"], ["TPU"])
        self.assertEqual(tpu["filament_max_volumetric_speed"], "3.2")

    def test_name_never_contains_at(self):
        self.assertEqual(sf.profile_name({"id": 9, "name": "PLA @ home", "vendor": {"name": "Acme"}}),
                         "Acme PLA home [Spoolman 9]")

    def test_new_profiles_have_no_info(self):
        self.syncer().sync()
        self.assertEqual(list(self.profiles.glob("*.info")), [])

    def test_second_sync_changes_nothing(self):
        self.syncer().sync()
        report = self.syncer().sync()
        self.assertFalse(report.restart_needed)
        self.assertEqual(report.pushed, [])

    def test_creates_missing_spoolman_fields_once(self):
        report = self.syncer().sync()
        self.assertIn("orca_filament_flow_ratio", report.fields_created)
        self.assertEqual(self.syncer().sync().fields_created, [])


class OrcaEdits(Base):
    def orca_saves(self, name, **changes):
        """What OrcaSlicer does on save: every value as a list, plus defaults it adds."""
        path = self.profiles / f"{name}.json"
        p = json.loads(path.read_text())
        for key, value in list(p.items()):
            if isinstance(value, str) and key not in sf.OWNED_KEYS:
                p[key] = [sf.canonical(value) if not isinstance(sf.canonical(value), (int, float))
                          else value]
        p.update({k: [v] for k, v in changes.items()})
        p["slow_down_min_speed"] = ["10"]
        path.write_text(json.dumps(p))

    def test_resave_without_edits_is_not_an_edit(self):
        self.syncer().sync()
        self.orca_saves("Geeetech PLA Marble [Spoolman 2]")
        self.assertEqual(self.syncer().push_saved("Geeetech PLA Marble [Spoolman 2]").pushed, [])
        self.assertEqual(self.spoolman.patches, [])

    def test_saved_edit_goes_to_spoolman(self):
        self.syncer().sync()
        self.orca_saves("Geeetech PLA Marble [Spoolman 2]", filament_flow_ratio="0.95", nozzle_temperature="225")
        report = self.syncer().push_saved("Geeetech PLA Marble [Spoolman 2]")
        self.assertEqual(len(report.pushed), 1)
        fid, extra = self.spoolman.patches[0]
        self.assertEqual(fid, 2)
        self.assertEqual(extra, {"orca_filament_flow_ratio": "0.95", "orca_nozzle_temperature": "225"})
        # Already in Spoolman: the next sync neither pushes again nor reverts the profile.
        report = self.syncer().sync()
        self.assertEqual(report.pushed, [])
        self.assertEqual(self.profile("Geeetech PLA Marble [Spoolman 2]")["filament_flow_ratio"], ["0.95"])

    def test_edit_made_while_plugin_was_off_is_pushed_on_sync(self):
        self.syncer().sync()
        self.orca_saves("Geeetech PLA Marble [Spoolman 2]", filament_retraction_length="0.6")
        report = self.syncer().sync()
        self.assertEqual(self.spoolman.patches, [(2, {"orca_filament_retraction_length": "0.6"})])
        self.assertEqual(report.pushed[0], "Geeetech PLA Marble [Spoolman 2]: filament_retraction_length")

    def test_spoolman_change_reaches_profile(self):
        self.syncer().sync()
        self.spoolman.spools[1]["filament"]["extra"]["orca_filament_flow_ratio"] = '"0.9"'
        report = self.syncer().sync()
        self.assertEqual(report.updated, ["Geeetech PLA Marble [Spoolman 2]"])
        self.assertEqual(self.profile("Geeetech PLA Marble [Spoolman 2]")["filament_flow_ratio"], ["0.9"])


class OrcaCloud(Base):
    NAME = "Geeetech PLA Marble [Spoolman 2]"

    def uploaded(self):
        (self.profiles / f"{self.NAME}.info").write_text(
            "sync_info = \nuser_id = u1\nsetting_id = PCLOUD\nbase_id = \nupdated_time = 100\n")

    def test_update_of_uploaded_profile_is_marked_for_upload(self):
        self.syncer().sync()
        self.uploaded()
        self.spoolman.spools[1]["filament"]["density"] = 1.3
        self.syncer().sync()
        info = sf.read_info(self.profiles / f"{self.NAME}.info")
        self.assertEqual(info["sync_info"], "update")
        self.assertEqual(info["setting_id"], "PCLOUD")
        self.assertGreater(int(info["updated_time"]), 100)

    def test_removed_uploaded_profile_is_deleted_from_cloud(self):
        self.syncer().sync()
        self.uploaded()
        self.spoolman.spools[1]["archived"] = True
        report = self.syncer().sync()
        self.assertEqual(report.removed, [self.NAME])
        self.assertFalse((self.profiles / f"{self.NAME}.json").exists())
        self.assertEqual(sf.read_info(self.profiles / f"{self.NAME}.info")["sync_info"], "delete")

    def test_removed_profile_written_back_by_orca_is_removed_again(self):
        self.syncer().sync()
        self.spoolman.spools[1]["archived"] = True
        self.syncer().sync()
        (self.profiles / f"{self.NAME}.json").write_text('{"filament_id": "SPOOLMAN_2"}')
        self.assertEqual(self.syncer().sync().removed, [self.NAME])
        self.assertEqual(self.syncer().sync().removed, [])

    def test_renamed_filament_keeps_cloud_identity(self):
        self.syncer().sync()
        self.uploaded()
        self.spoolman.spools[1]["filament"]["name"] = "Geeetech PLA Marble Grey"
        self.syncer().sync()
        new = self.profiles / "Geeetech PLA Marble Grey [Spoolman 2]"
        self.assertFalse((self.profiles / f"{self.NAME}.json").exists())
        self.assertEqual(sf.read_info(new.with_suffix(".info"))["setting_id"], "PCLOUD")


class Security(Base):
    def test_only_known_settings_are_taken_from_spoolman(self):
        self.spoolman.spools[1]["filament"]["extra"].update({
            "orca_filament_start_gcode": '"M104 S300"', "orca_filament_id": '"X"', "orca_inherits": '"Y"'})
        self.syncer().sync()
        p = self.profile("Geeetech PLA Marble [Spoolman 2]")
        self.assertEqual(p["filament_start_gcode"], '"; Filament gcode\\n"')
        self.assertEqual(p["filament_id"], "SPOOLMAN_2")
        self.assertEqual(p["inherits"], "")

    def test_hostile_names_stay_in_the_profile_folder(self):
        for hostile in ("..\\..\\evil", "../../evil", "a:b*c?<d>|e", "x\x00y\nz", "...", ""):
            name = sf.profile_name({"id": 5, "name": hostile, "vendor": {"name": ""}})
            self.assertNotRegex(name, r'[\\/:*?"<>|\x00-\x1f]')
            path = sf.profile_path(self.profiles, name)
            self.assertEqual(path.parent, self.profiles)
        with self.assertRaises(sf.SpoolmanError):
            sf.profile_path(self.profiles, "../escape")

    def test_users_own_profile_with_the_same_name_is_left_alone(self):
        self.profiles.mkdir(parents=True)
        mine = self.profiles / "Geeetech PLA Marble [Spoolman 2].json"
        mine.write_text('{"name": "mine", "inherits": "Generic PLA @System"}')
        report = self.syncer().sync()
        self.assertEqual(json.loads(mine.read_text())["name"], "mine")
        self.assertTrue(any("not a Spoolman Filaments profile" in e for e in report.errors))

    def test_credentials_are_sent_but_never_shown(self):
        client = sf.Spoolman("https://me:s3cret@spoolman.test:7912")
        self.assertEqual(client.display_url, "https://spoolman.test:7912")
        with self.assertRaises(sf.SpoolmanError) as ctx:
            sf.Spoolman("http://me:s3cret@127.0.0.1:9", timeout=1).request("GET", "/api/v1/info")
        self.assertNotIn("s3cret", str(ctx.exception))


class Values(unittest.TestCase):
    def test_canonical(self):
        self.assertEqual(sf.canonical(["250"]), sf.canonical("250"))
        self.assertEqual(sf.canonical('"; gcode\\n"'), sf.canonical(["; gcode\n"]))
        self.assertEqual(sf.canonical("0.950"), sf.canonical(["0.95"]))

    def test_encode_extra(self):
        self.assertEqual(sf.encode_extra({"field_type": "integer"}, ["225"]), "225")
        self.assertEqual(sf.encode_extra({"field_type": "float"}, ["0.95"]), "0.95")
        self.assertEqual(sf.encode_extra({"field_type": "text"}, ["hello"]), '"hello"')
        self.assertEqual(sf.encode_extra({"field_type": "boolean"}, ["1"]), "true")
        self.assertIsNone(sf.encode_extra({"field_type": "float"}, ["nil"]))

    def test_first_serialized(self):
        self.assertEqual(sf.first_serialized('"PLA";"PETG"'), "PLA")
        self.assertEqual(sf.first_serialized("PLA"), "PLA")
        self.assertEqual(sf.first_serialized('"Generic"'), "Generic")


if __name__ == "__main__":
    unittest.main()


def spool(sid, fid, remaining=500.0, last_used=None, archived=False):
    return {"id": sid, "filament": {"id": fid}, "remaining_weight": remaining, "last_used": last_used,
            "archived": archived}


GCODE = """; HEADER_BLOCK_START
;TYPE:Custom
; filament start gcode
G1 X0 Y0
;LAYER_CHANGE
G1 Z0.2
T1
G1 X1
T0
; EXECUTABLE_BLOCK_END
; CONFIG_BLOCK_START
; filament_ids = SPOOLMAN_3;GFL99
; CONFIG_BLOCK_END
"""


class ChooseSpool(unittest.TestCase):
    def test_most_recently_used_wins(self):
        spools = [spool(1, 3, last_used="2026-11-01T10:00:00"), spool(2, 3, last_used="2026-12-01T10:00:00"),
                  spool(3, 3)]
        self.assertEqual(sf.choose_spool(spools)["id"], 2)

    def test_empty_and_archived_spools_skipped(self):
        spools = [spool(1, 3, remaining=0, last_used="2026-12-10T10:00:00"),
                  spool(2, 3, archived=True, last_used="2026-12-11T10:00:00"),
                  spool(3, 3, last_used="2026-12-01T10:00:00")]
        self.assertEqual(sf.choose_spool(spools)["id"], 3)

    def test_unused_spools_least_remaining_first(self):
        self.assertEqual(sf.choose_spool([spool(1, 3, 1000), spool(2, 3, 250), spool(3, 3, None)])["id"], 2)

    def test_all_empty_still_picks_one(self):
        self.assertEqual(sf.choose_spool([spool(4, 3, 0)])["id"], 4)

    def test_none(self):
        self.assertIsNone(sf.choose_spool([spool(1, 3, archived=True)]))


class ActiveSpool(unittest.TestCase):
    def test_filament_ids(self):
        self.assertEqual(sf.parse_filament_ids("SPOOLMAN_3;GFL99"), ["SPOOLMAN_3", "GFL99"])
        self.assertEqual(sf.parse_filament_ids('["SPOOLMAN_3", "GFL99"]'), ["SPOOLMAN_3", "GFL99"])
        self.assertEqual(sf.parse_filament_ids(["SPOOLMAN_3"]), ["SPOOLMAN_3"])
        self.assertEqual(sf.filament_ids_in_gcode(GCODE.splitlines()), ["SPOOLMAN_3", "GFL99"])
        self.assertIsNone(sf.spoolman_filament_id("GFL99"))
        self.assertIsNone(sf.spoolman_filament_id("SPOOLMAN_x"))

    def test_tools_map_to_spools_by_filament(self):
        spools = [spool(7, 3), spool(8, 4)]
        self.assertEqual(sf.spools_for_tools(["SPOOLMAN_4", "GFL99", "SPOOLMAN_3"], spools), {0: 8, 2: 7})

    def test_inject_after_filament_start_and_tool_changes(self):
        lines, inserted = sf.inject_active_spool(GCODE.splitlines(keepends=True), {0: 7, 1: 9}, sf.DEFAULT_MACRO)
        text = "".join(lines)
        self.assertEqual(inserted, [(0, 7), (1, 9), (0, 7)])
        self.assertIn("; filament start gcode\n; >>> spoolman active spool\nSET_ACTIVE_SPOOL ID=7\n", text)
        self.assertIn("T1\n; >>> spoolman active spool\nSET_ACTIVE_SPOOL ID=9\n", text)

    def test_inject_without_markers_goes_before_first_layer(self):
        lines, inserted = sf.inject_active_spool(["G28\n", ";LAYER_CHANGE\n", "G1 Z0.2\n"], {0: 7}, "SPOOL {id}")
        self.assertEqual(lines, ["G28\n", sf.MARK_BEGIN + "\nSPOOL 7\n" + sf.MARK_END + "\n",
                                 ";LAYER_CHANGE\n", "G1 Z0.2\n"])
        self.assertEqual(inserted, [(0, 7)])

    def test_inject_is_idempotent(self):
        lines, _ = sf.inject_active_spool(GCODE.splitlines(keepends=True), {0: 7}, sf.DEFAULT_MACRO)
        again, inserted = sf.inject_active_spool(lines, {0: 7}, sf.DEFAULT_MACRO)
        self.assertEqual(inserted, [])
        self.assertEqual(again, lines)

    def test_crlf_kept(self):
        lines, _ = sf.inject_active_spool(["; filament start gcode\r\n", "G1\r\n"], {0: 7}, sf.DEFAULT_MACRO)
        self.assertTrue(all(line.endswith("\r\n") for line in "".join(lines).splitlines(keepends=True)))

    def test_clean_macro(self):
        self.assertEqual(sf.clean_macro("  MY_SPOOL S={id}\nG28"), "MY_SPOOL S={id}")
        self.assertEqual(sf.clean_macro("SET_ACTIVE_SPOOL"), sf.DEFAULT_MACRO)
        self.assertEqual(sf.clean_macro(""), sf.DEFAULT_MACRO)

    def test_file_round_trip(self):
        spoolman = FakeSpoolman([filament(3, "eSUN", "PLA+ white", "PLA")])
        spoolman.spools.append({"id": 2, "archived": False, "filament": spoolman.spools[0]["filament"],
                                "remaining_weight": 800, "last_used": "2026-12-11T10:00:00"})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "print.gcode"
            path.write_text(GCODE)
            self.assertEqual(sf.set_active_spool_in_file(path, spoolman, sf.DEFAULT_MACRO), [(0, 2), (0, 2)])
            self.assertIn("SET_ACTIVE_SPOOL ID=2", path.read_text())
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["print.gcode"])

    def test_file_without_spoolman_profiles_untouched(self):
        spoolman = FakeSpoolman([])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "print.gcode"
            path.write_text("; filament start gcode\n; filament_ids = GFL99\n")
            self.assertEqual(sf.set_active_spool_in_file(path, spoolman, sf.DEFAULT_MACRO), [])
            self.assertEqual(spoolman.spools, [])


class SharedProfiles(Base):
    def setUp(self):
        super().setUp()
        self.spoolman = FakeSpoolman([
            filament(4, "JAYO", "Black", "PLA+", profile='"JAYO PLA+"'),
            filament(7, "JAYO", "Red", "PLA+", profile='"JAYO PLA+"'),
            filament(9, "eSun", "Black", "PLA+"),
        ])

    def test_filaments_with_same_profile_share_one(self):
        report = self.syncer().sync()
        self.assertEqual(sorted(report.created), ["JAYO PLA+ [Spoolman]", "eSun Black [Spoolman 9]"])
        p = self.profile("JAYO PLA+ [Spoolman]")
        self.assertEqual(p["filament_id"], "SPOOLMAN_4")
        self.assertEqual(p["filament_type"], ["PLA"])
        self.assertIn(sf.PROFILE_FIELD, report.fields_created)

    def test_saved_edit_goes_to_every_member(self):
        self.syncer().sync()
        path = self.profiles / "JAYO PLA+ [Spoolman].json"
        p = json.loads(path.read_text())
        p["nozzle_temperature"] = ["205"]
        path.write_text(json.dumps(p))
        self.syncer().push_saved("JAYO PLA+ [Spoolman]")
        self.assertEqual(sorted(fid for fid, _ in self.spoolman.patches), [4, 7])

    def test_leaving_the_group_splits_the_profile(self):
        self.syncer().sync()
        self.spoolman.spools[1]["filament"]["extra"][sf.PROFILE_FIELD] = '""'
        report = self.syncer().sync()
        self.assertEqual(report.created, ["JAYO Red [Spoolman 7]"])
        self.assertTrue((self.profiles / "JAYO PLA+ [Spoolman].json").exists())

    def test_ungrouping_everything_removes_the_shared_profile(self):
        self.syncer().sync()
        for spool in self.spoolman.spools:
            spool["filament"]["extra"][sf.PROFILE_FIELD] = '""'
        report = self.syncer().sync()
        self.assertEqual(report.removed, ["JAYO PLA+ [Spoolman]"])
        self.assertFalse((self.profiles / "JAYO PLA+ [Spoolman].json").exists())

    def test_spool_follows_slot_colour_within_the_group(self):
        black = {"id": 4, "color_hex": "000000", "extra": {sf.PROFILE_FIELD: '"JAYO PLA+"'}}
        red = {"id": 7, "color_hex": "FF0000", "extra": {sf.PROFILE_FIELD: '"JAYO PLA+"'}}
        spools = [{"id": 40, "filament": black, "last_used": "2026-12-11T10:00:00"},
                  {"id": 70, "filament": red, "last_used": "2026-12-01T10:00:00"}]
        self.assertEqual(sf.spools_for_tools(["SPOOLMAN_4"], spools, ["#ff0000"]), {0: 70})
        self.assertEqual(sf.spools_for_tools(["SPOOLMAN_4"], spools, ["#00FF00"]), {0: 40})  # no match: last used
        self.assertEqual(sf.spools_for_tools(["SPOOLMAN_4"], spools), {0: 40})


def shared_spool(sid, fid, profile, colour, remaining=500.0, last_used=None):
    data = spool(sid, fid, remaining, last_used)
    data["filament"] = {"id": fid, "name": f"Colour {fid}", "material": "PLA+", "color_hex": colour,
                        "vendor": {"name": "eSUN"}, "extra": {"orca_profile": json.dumps(profile)} if profile else {}}
    return data


class PickedSpool(unittest.TestCase):
    """Choose Spool: a spool picked for a slot is the one the G-code names."""

    def setUp(self):
        # Spool 1 is the one on the printer but reads 0 g; spool 16 is a new spool of the same filament.
        self.spools = [shared_spool(1, 8, "eSUN PLA+", "a88567", remaining=0, last_used="2026-12-11T14:31:12Z"),
                       shared_spool(16, 8, "eSUN PLA+", "a88567", remaining=3000),
                       shared_spool(17, 17, "eSUN PLA+", "ffffff", remaining=3000),
                       shared_spool(20, 30, "", "000000", remaining=800)]

    def test_pin_wins_over_the_guess(self):
        self.assertEqual(sf.spools_for_tools(["SPOOLMAN_8"], self.spools, ["#A88567"]), {0: 16})
        pins = {"1": {"spool": 1, "filament_id": "SPOOLMAN_8"}}
        self.assertEqual(sf.spools_for_tools(["SPOOLMAN_8"], self.spools, ["#A88567"], pins), {0: 1})

    def test_pin_dropped_when_the_slot_holds_another_profile(self):
        pins = {"1": {"spool": 1, "filament_id": "SPOOLMAN_8"}}
        self.assertEqual(sf.spools_for_tools(["SPOOLMAN_30"], self.spools, None, pins), {0: 20})

    def test_pin_dropped_when_the_spool_is_archived(self):
        pins = {"1": {"spool": 99, "filament_id": "SPOOLMAN_8"}}
        self.assertEqual(sf.pinned_spools(pins, ["SPOOLMAN_8"], self.spools), {})

    def test_pins_per_slot(self):
        pins = {"2": {"spool": 17, "filament_id": "SPOOLMAN_8"}, "1": {"spool": 20, "filament_id": "SPOOLMAN_30"},
                "bad": {"spool": 1}}
        self.assertEqual(sf.pinned_spools(pins, ["SPOOLMAN_30", "SPOOLMAN_8"], self.spools), {0: 20, 1: 17})

    def test_choices_carry_the_shared_profile(self):
        rows = {r["id"]: r for r in sf.spool_choices(self.spools)}
        self.assertEqual(rows[17]["profile"], "eSUN PLA+ [Spoolman]")
        self.assertEqual(rows[17]["filament_id"], "SPOOLMAN_8")  # the profile's lead filament
        self.assertEqual(rows[17]["colour"], "#FFFFFF")
        self.assertEqual(rows[20]["filament_id"], "SPOOLMAN_30")
        self.assertEqual(rows[1]["remaining"], 0.0)

    def test_choices_recent_first_then_by_id(self):
        self.assertEqual([r["id"] for r in sf.spool_choices(self.spools)], [1, 16, 17, 20])
        later = self.spools + [shared_spool(5, 30, "", "000000", last_used="2026-12-12T08:00:00Z")]
        self.assertEqual([r["id"] for r in sf.spool_choices(later)][:2], [5, 1])

    def test_pin_survives_in_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "print.gcode"
            path.write_text(GCODE.replace("SPOOLMAN_3;GFL99", "SPOOLMAN_8"))
            fake = type("S", (), {"active_spools": lambda _self: self.spools})()
            pins = {"1": {"spool": 1, "filament_id": "SPOOLMAN_8"}}
            self.assertEqual(set(sf.set_active_spool_in_file(path, fake, sf.DEFAULT_MACRO, pins=pins)), {(0, 1)})
            self.assertIn("SET_ACTIVE_SPOOL ID=1\n", path.read_text())
