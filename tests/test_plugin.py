"""Sync logic tests. Run: python3 -m unittest discover -s tests"""

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import spoolman_for_orcaslicer as sf


def system(name, vendor, material, compatible=True, **config):
    base = {
        "filament_type": f'"{material}"',
        "filament_vendor": f'"{vendor}"',
        "nozzle_temperature": "220",
        "filament_flow_ratio": "0.98",
        "filament_max_volumetric_speed": "12",
        "filament_start_gcode": '"; Filament gcode\\n"',
        "compatible_printers": "",
        "filament_retraction_length": "nil",
        # A system profile names every retraction override, "nil" when it sets none.
        **{
            k: "nil"
            for k in sf.SYNCED
            if k.startswith(("filament_retract", "filament_deretract", "filament_wipe", "filament_z_hop"))
        },
        "inherits": "",
        "filament_settings_id": f'"{name}"',
    }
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
    return {
        "id": fid,
        "name": name,
        "material": material,
        "vendor": {"name": vendor},
        "color_hex": "FFFFFF",
        "density": 1.24,
        "diameter": 1.75,
        "price": 20.0,
        "weight": 1000.0,
        "settings_extruder_temp": 215,
        "settings_bed_temp": 60,
        "extra": {f"orca_{k}": v for k, v in extra.items()},
    }


class FakeSpoolman(sf.Spoolman):
    """In-memory Spoolman speaking the same API subset."""

    def __init__(self, filaments, fields=None):
        super().__init__("http://spoolman.test")
        self.data = [{"id": i + 1, "archived": False, "filament": f} for i, f in enumerate(filaments)]
        self.field_defs = {k: {"key": k, "field_type": "float"} for k in (fields or [])}
        self.patches = []

    def request(self, method, path, body=None):
        if method == "GET" and path.startswith("/api/v1/spool"):
            return copy.deepcopy([s for s in self.data if not s["archived"]])
        if method == "GET" and path == "/api/v1/field/filament":
            return list(copy.deepcopy(self.field_defs).values())
        if method == "POST" and path.startswith("/api/v1/field/filament/"):
            key = path.rsplit("/", 1)[1]
            self.field_defs[key] = {"key": key, **body}
            return self.field_defs[key]
        if method == "GET" and path.startswith("/api/v1/filament/"):
            fid = int(path.rsplit("/", 1)[1])
            return copy.deepcopy(next(s["filament"] for s in self.data if s["filament"]["id"] == fid))
        if method == "PATCH" and path.startswith("/api/v1/filament/"):
            # Like Spoolman 0.23: `extra` replaces the filament's extra fields as a whole.
            fid = int(path.rsplit("/", 1)[1])
            self.patches.append((fid, body["extra"]))
            for spool in self.data:
                if spool["filament"]["id"] == fid:
                    spool["filament"]["extra"] = copy.deepcopy(body["extra"])
            return {}
        if method == "PUT" and path.endswith("/use"):
            sid = int(path.split("/")[-2])
            self.uses = [*getattr(self, "uses", []), (sid, body["use_weight"])]
            return {}
        raise AssertionError(f"unexpected {method} {path}")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.profiles = root / "user" / "u1" / "filament"
        self.state = root / "plugin_data" / "state.json"
        self.spoolman = FakeSpoolman(
            [
                filament(1, "SUNLU", "SUNLU pla matte white", "PLA", filament_flow_ratio='"1.0136"'),
                filament(2, "Geeetech", "Geeetech PLA Marble", "PLA"),
                filament(3, "Keleidi", "Keleidi TPU 95A white", "Flexible (TPU)"),
            ]
        )

    def tearDown(self):
        self.tmp.cleanup()

    def syncer(self):
        return sf.Syncer(self.spoolman, catalog(), self.profiles, self.state, per_spool=False)

    def profile(self, name):
        return json.loads((self.profiles / f"{name}.json").read_text())


class ParentChoice(unittest.TestCase):
    def parent(self, vendor, name, material):
        return sf.closest_system_profile(catalog(), {"name": name, "vendor": {"name": vendor}}, material)

    def test_vendor_and_modifier(self):
        self.assertEqual(self.parent("SUNLU", "SUNLU pla matte white", "PLA"), "SUNLU PLA Matte @System")

    def test_compatible_printer_variant_preferred(self):
        self.assertEqual(self.parent("Elegoo", "ELEGOO PLA pro silver", "PLA"), "Elegoo PLA PRO @System")

    def test_generic_fallback_prefers_printer_tuned(self):
        self.assertEqual(self.parent("Geeetech", "Geeetech PLA Marble", "PLA"), "Generic PLA @Elegoo Centauri")

    def test_material_in_parentheses(self):
        self.assertEqual(sf.material_of({"material": "Flexible (TPU)"}), "TPU")
        self.assertEqual(self.parent("Keleidi", "Keleidi TPU 95A", "TPU"), "Generic TPU @System")

    def test_plus_material_falls_back_to_base_type(self):
        self.assertEqual(sf.without_plus("PLA+"), "PLA")
        self.assertEqual(sf.without_plus("PETG Plus"), "PETG")
        self.assertEqual(sf.without_plus("PLA"), "PLA")
        profile, parent = sf.build_preset(
            catalog(), filament(8, "eSun", "PLA+ Bone White", "PLA+"), "P", "SPOOLMAN_1", "2.5.0.0"
        )
        self.assertEqual(parent, "eSUN PLA+ @System")
        self.assertEqual(profile["filament_type"], ["PLA"])
        _, parent = sf.build_preset(catalog(), filament(4, "JAYO", "PLA+ Black", "PLA+"), "P", "SPOOLMAN_1", "2.5.0.0")
        self.assertEqual(parent, "Generic PLA @Elegoo Centauri")

    def test_unknown_material(self):
        self.assertIsNone(self.parent("X", "X Unobtainium", "UNOBTAINIUM"))


class Generate(Base):
    def test_profile_contents(self):
        report = self.syncer().sync()
        self.assertEqual(len(report.created), 3)
        p = self.profile("SUNLU pla matte white")
        self.assertEqual(p["filament_id"], "SPOOLMAN_1")
        self.assertEqual(p["inherits"], "")
        self.assertEqual(p["compatible_printers"], [])
        self.assertEqual(p["filament_flow_ratio"], ["1.0136"])  # orca_ extra wins
        self.assertEqual(p["nozzle_temperature"], ["215"])  # Spoolman field beats parent
        self.assertEqual(p["hot_plate_temp"], ["60"])
        self.assertEqual(p["filament_cost"], ["20"])
        self.assertEqual(p["filament_start_gcode"], '"; Filament gcode\\n"')  # parent value, serialized
        tpu = self.profile("Keleidi TPU 95A white")
        self.assertEqual(tpu["filament_type"], ["TPU"])
        self.assertEqual(tpu["filament_max_volumetric_speed"], "3.2")

    def test_name_never_contains_at(self):
        self.assertEqual(
            sf.filament_preset_name([{"id": 9, "name": "PLA @ home", "vendor": {"name": "Acme"}}]), "Acme PLA home"
        )

    def test_new_profiles_have_no_info(self):
        self.syncer().sync()
        self.assertEqual(list(self.profiles.glob("*.info")), [])

    def test_second_sync_changes_nothing(self):
        self.syncer().sync()
        report = self.syncer().sync()
        self.assertFalse(report.needs_restart)
        self.assertEqual(report.pushed, [])

    def test_creates_missing_spoolman_fields_once(self):
        report = self.syncer().sync()
        self.assertIn("orca_filament_flow_ratio", report.fields_added)
        self.assertEqual(self.syncer().sync().fields_added, [])


class OrcaEdits(Base):
    def orca_saves(self, name, **changes):
        """What OrcaSlicer does on save: every value as a list, plus defaults it adds."""
        path = self.profiles / f"{name}.json"
        p = json.loads(path.read_text())
        for key, value in list(p.items()):
            if isinstance(value, str) and key not in sf.OURS:
                p[key] = [sf.canonical(value) if not isinstance(sf.canonical(value), (int, float)) else value]
        p.update({k: [v] for k, v in changes.items()})
        p["slow_down_min_speed"] = ["10"]
        path.write_text(json.dumps(p))

    def test_resave_without_edits_is_not_an_edit(self):
        self.syncer().sync()
        self.orca_saves("Geeetech PLA Marble")
        self.assertEqual(self.syncer().push_saved("Geeetech PLA Marble").pushed, [])
        self.assertEqual(self.spoolman.patches, [])

    def test_saved_edit_goes_to_spoolman(self):
        self.syncer().sync()
        self.orca_saves("Geeetech PLA Marble", filament_flow_ratio="0.95", nozzle_temperature="225")
        report = self.syncer().push_saved("Geeetech PLA Marble")
        self.assertEqual(len(report.pushed), 1)
        fid, extra = self.spoolman.patches[0]
        self.assertEqual(fid, 2)
        self.assertEqual(extra, {"orca_filament_flow_ratio": "0.95", "orca_nozzle_temperature": "225"})
        # Already in Spoolman: the next sync neither pushes again nor reverts the profile.
        report = self.syncer().sync()
        self.assertEqual(report.pushed, [])
        self.assertEqual(self.profile("Geeetech PLA Marble")["filament_flow_ratio"], ["0.95"])

    def test_edit_made_while_plugin_was_off_is_pushed_on_sync(self):
        self.syncer().sync()
        self.orca_saves("Geeetech PLA Marble", filament_retraction_length="0.6")
        report = self.syncer().sync()
        self.assertEqual(self.spoolman.patches, [(2, {"orca_filament_retraction_length": "0.6"})])
        self.assertEqual(report.pushed[0], "Geeetech PLA Marble: filament_retraction_length")

    def test_spoolman_change_reaches_profile(self):
        self.syncer().sync()
        self.spoolman.data[1]["filament"]["extra"]["orca_filament_flow_ratio"] = '"0.9"'
        report = self.syncer().sync()
        self.assertEqual(report.updated, ["Geeetech PLA Marble"])
        self.assertEqual(self.profile("Geeetech PLA Marble")["filament_flow_ratio"], ["0.9"])


class Retraction(OrcaEdits):
    """Filament retraction overrides live in Spoolman, so a filament brings its own."""

    NAME = "Geeetech PLA Marble"

    def set_extra(self, fid, **values):
        self.spoolman.data[fid - 1]["filament"]["extra"].update({f"orca_{k}": v for k, v in values.items()})

    def test_fields_created_with_their_types(self):
        self.syncer().sync()
        defs = self.spoolman.field_defs
        self.assertEqual(defs["orca_filament_z_hop"]["field_type"], "float")
        self.assertEqual(defs["orca_filament_wipe"]["field_type"], "boolean")
        self.assertEqual(defs["orca_filament_z_hop_types"]["field_type"], "choice")
        self.assertEqual(
            defs["orca_filament_z_hop_types"]["choices"], ["Auto Lift", "Normal Lift", "Slope Lift", "Spiral Lift"]
        )
        self.assertFalse(defs["orca_filament_z_hop_types"]["multi_choice"])
        self.assertEqual(defs["orca_filament_retract_before_wipe"]["unit"], "%")

    def test_spoolman_values_reach_the_preset(self):
        self.set_extra(
            2,
            filament_z_hop="0.4",
            filament_z_hop_types='"Spiral Lift"',
            filament_wipe="true",
            filament_wipe_distance="1.5",
            filament_retract_before_wipe="70",
            filament_deretraction_speed="25",
            filament_retraction_minimum_travel="2",
            filament_retract_when_changing_layer="false",
        )
        self.syncer().sync()
        p = self.profile(self.NAME)
        self.assertEqual(p["filament_z_hop"], ["0.4"])
        self.assertEqual(p["filament_z_hop_types"], ["Spiral Lift"])
        self.assertEqual(p["filament_wipe"], ["1"])
        self.assertEqual(p["filament_wipe_distance"], ["1.5"])
        self.assertEqual(p["filament_retract_before_wipe"], ["70%"])
        self.assertEqual(p["filament_deretraction_speed"], ["25"])
        self.assertEqual(p["filament_retraction_minimum_travel"], ["2"])
        self.assertEqual(p["filament_retract_when_changing_layer"], ["0"])

    def test_empty_field_is_no_override(self):
        self.syncer().sync()
        p = self.profile(self.NAME)
        self.assertEqual(p["filament_retraction_length"], "nil")
        self.assertEqual(p["filament_z_hop"], "nil")
        self.assertEqual(p["filament_z_hop_types"], "nil")

    def test_orca_edits_go_to_spoolman(self):
        self.set_extra(2, filament_z_hop="0.4")
        self.syncer().sync()
        self.orca_saves(
            self.NAME, filament_retract_before_wipe="50%", filament_z_hop_types="Slope Lift", filament_wipe="1"
        )
        self.syncer().push_saved(self.NAME)
        extra = self.spoolman.data[1]["filament"]["extra"]
        self.assertEqual(extra["orca_filament_retract_before_wipe"], "50.0")
        self.assertEqual(extra["orca_filament_z_hop_types"], '"Slope Lift"')
        self.assertEqual(extra["orca_filament_wipe"], "true")
        self.assertEqual(extra["orca_filament_z_hop"], "0.4")

    def test_clearing_in_orca_clears_the_field(self):
        self.set_extra(2, filament_z_hop="0.4")
        self.syncer().sync()
        self.orca_saves(self.NAME, filament_z_hop="nil")
        self.syncer().push_saved(self.NAME)
        self.assertNotIn("orca_filament_z_hop", self.spoolman.data[1]["filament"]["extra"])
        self.syncer().sync()
        self.assertEqual(sf.canonical(self.profile(self.NAME)["filament_z_hop"]), "nil")

    def test_push_keeps_the_other_extra_fields(self):
        # Spoolman 0.23 replaces `extra` on PATCH: the plugin must send the fields it didn't change too.
        self.set_extra(2, filament_retraction_length="0.8", filament_retraction_speed="30")
        self.spoolman.data[1]["filament"]["extra"]["notes_by_user"] = '"keep me"'
        self.syncer().sync()
        self.orca_saves(self.NAME, filament_z_hop="0.2")
        self.syncer().push_saved(self.NAME)
        extra = self.spoolman.data[1]["filament"]["extra"]
        self.assertEqual(extra["orca_filament_retraction_length"], "0.8")
        self.assertEqual(extra["orca_filament_retraction_speed"], "30")
        self.assertEqual(extra["notes_by_user"], '"keep me"')
        self.assertEqual(extra["orca_filament_z_hop"], "0.2")


class OrcaCloud(Base):
    NAME = "Geeetech PLA Marble"

    def uploaded(self):
        (self.profiles / f"{self.NAME}.info").write_text(
            "sync_info = \nuser_id = u1\nsetting_id = PCLOUD\nbase_id = \nupdated_time = 100\n"
        )

    def test_update_of_uploaded_profile_is_marked_for_upload(self):
        self.syncer().sync()
        self.uploaded()
        self.spoolman.data[1]["filament"]["density"] = 1.3
        self.syncer().sync()
        info = sf.read_info(self.profiles / f"{self.NAME}.info")
        self.assertEqual(info["sync_info"], "update")
        self.assertEqual(info["setting_id"], "PCLOUD")
        self.assertGreater(int(info["updated_time"]), 100)

    def test_removed_uploaded_profile_is_deleted_from_cloud(self):
        self.syncer().sync()
        self.uploaded()
        self.spoolman.data[1]["archived"] = True
        report = self.syncer().sync()
        self.assertEqual(report.removed, [self.NAME])
        self.assertFalse((self.profiles / f"{self.NAME}.json").exists())
        self.assertEqual(sf.read_info(self.profiles / f"{self.NAME}.info")["sync_info"], "delete")

    def test_removed_profile_written_back_by_orca_is_removed_again(self):
        self.syncer().sync()
        self.spoolman.data[1]["archived"] = True
        self.syncer().sync()
        (self.profiles / f"{self.NAME}.json").write_text('{"filament_id": "SPOOLMAN_2"}')
        self.assertEqual(self.syncer().sync().removed, [self.NAME])
        self.assertEqual(self.syncer().sync().removed, [])

    def test_renamed_filament_is_renamed_where_the_app_follows(self):
        self.syncer().sync()
        self.uploaded()
        self.spoolman.data[1]["filament"]["name"] = "Geeetech PLA Marble Grey"
        new = self.profiles / "Geeetech PLA Marble Grey.json"
        self.syncer().sync()  # no running app to follow: the name stays
        self.assertFalse(new.exists())
        syncer = self.syncer()
        syncer.rename_live = lambda old, name: True  # the app took the new profile and deleted the old
        self.assertEqual(syncer.sync(live=True).renamed, [f"{self.NAME} → Geeetech PLA Marble Grey"])
        self.assertTrue(new.exists())
        self.assertFalse((self.profiles / f"{self.NAME}.json").exists())
        # A new cloud copy; the old one is marked for deletion should the app's delete not have run.
        self.assertFalse(new.with_suffix(".info").exists())
        self.assertEqual(sf.read_info(self.profiles / f"{self.NAME}.info")["sync_info"], "delete")


class Security(Base):
    def test_only_known_settings_are_taken_from_spoolman(self):
        self.spoolman.data[1]["filament"]["extra"].update(
            {"orca_filament_start_gcode": '"M104 S300"', "orca_filament_id": '"X"', "orca_inherits": '"Y"'}
        )
        self.syncer().sync()
        p = self.profile("Geeetech PLA Marble")
        self.assertEqual(p["filament_start_gcode"], '"; Filament gcode\\n"')
        self.assertEqual(p["filament_id"], "SPOOLMAN_2")
        self.assertEqual(p["inherits"], "")

    def test_hostile_names_stay_in_the_profile_folder(self):
        for hostile in ("..\\..\\evil", "../../evil", "a:b*c?<d>|e", "x\x00y\nz", "...", ""):
            name = sf.filament_preset_name([{"id": 5, "name": hostile, "vendor": {"name": ""}}])
            self.assertNotRegex(name, r'[\\/:*?"<>|\x00-\x1f]')
            path = sf.preset_path(self.profiles, name)
            self.assertEqual(path.parent, self.profiles)
        with self.assertRaises(sf.SpoolmanError):
            sf.preset_path(self.profiles, "../escape")

    def test_users_own_profile_with_the_same_name_is_left_alone(self):
        self.profiles.mkdir(parents=True)
        mine = self.profiles / "Geeetech PLA Marble.json"
        mine.write_text('{"name": "mine", "inherits": "Generic PLA @System"}')
        report = self.syncer().sync()
        self.assertEqual(json.loads(mine.read_text())["name"], "mine")
        self.assertTrue(any("not a Spoolman one" in e for e in report.errors))

    def test_credentials_are_sent_but_never_shown(self):
        client = sf.Spoolman("https://me:s3cret@spoolman.test:7912")
        self.assertEqual(client.shown_url, "https://spoolman.test:7912")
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
        self.assertEqual(sf.first_value('"PLA";"PETG"'), "PLA")
        self.assertEqual(sf.first_value("PLA"), "PLA")
        self.assertEqual(sf.first_value('"Generic"'), "Generic")


class Upgrade(unittest.TestCase):
    def test_state_from_the_earlier_name_keeps_edits_detectable(self):
        state = {
            "spool:4": {"name": "A", "generated": {"x": ["1"]}, "members": [4, 7]},
            "9": {"name": "B", "removed": True},
        }
        self.assertEqual(
            sf.upgrade_state(state),
            {
                "spool:4": {"name": "A", "built": {"x": ["1"]}, "shares_with": [4, 7]},
                "9": {"name": "B", "removed": True},
            },
        )

    def test_split_list(self):
        self.assertEqual(sf.split_list('["SPOOLMAN_S4", "GFL99"]'), ["SPOOLMAN_S4", "GFL99"])
        self.assertEqual(sf.split_list('"#FF0000";"#00FF00"'), ["#FF0000", "#00FF00"])
        self.assertEqual(sf.split_list(["a", '"b"']), ["a", "b"])
        self.assertEqual(sf.split_list(None), [])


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
        return sf.book_estimate(lines, self.spoolman, ids, [], self.ledger, now=now)

    def test_grams_per_slot(self):
        self.assertEqual(sf.grams_by_tool(self.FOOTER, 2), {0: 1.23, 1: 0.40})
        self.assertEqual(sf.grams_by_tool(["; filament used [g] = 1.23\n"], 1), {0: 1.23})
        # Only the filaments the print uses, named by the header's 1-based slots.
        self.assertEqual(sf.grams_by_tool(["; filament: 3\n", "; filament used [g] = 2.5\n"], 3), {2: 2.5})
        self.assertEqual(sf.grams_by_tool(["; filament used [g] = 1, 2\n"], 3), {})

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


def spool(sid, fid, remaining=500.0, last_used=None, archived=False):
    return {
        "id": sid,
        "filament": {"id": fid},
        "remaining_weight": remaining,
        "last_used": last_used,
        "archived": archived,
    }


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
        spools = [
            spool(1, 3, last_used="2026-11-01T10:00:00"),
            spool(2, 3, last_used="2026-12-01T10:00:00"),
            spool(3, 3),
        ]
        self.assertEqual(sf.likeliest_spool(spools)["id"], 2)

    def test_empty_and_archived_spools_skipped(self):
        spools = [
            spool(1, 3, remaining=0, last_used="2026-12-10T10:00:00"),
            spool(2, 3, archived=True, last_used="2026-12-11T10:00:00"),
            spool(3, 3, last_used="2026-12-01T10:00:00"),
        ]
        self.assertEqual(sf.likeliest_spool(spools)["id"], 3)

    def test_unused_spools_least_remaining_first(self):
        self.assertEqual(sf.likeliest_spool([spool(1, 3, 1000), spool(2, 3, 250), spool(3, 3, None)])["id"], 2)

    def test_all_empty_still_picks_one(self):
        self.assertEqual(sf.likeliest_spool([spool(4, 3, 0)])["id"], 4)

    def test_none(self):
        self.assertIsNone(sf.likeliest_spool([spool(1, 3, archived=True)]))


class ActiveSpool(unittest.TestCase):
    def test_filament_ids(self):
        self.assertEqual(sf.split_list("SPOOLMAN_3;GFL99"), ["SPOOLMAN_3", "GFL99"])
        self.assertEqual(sf.split_list('["SPOOLMAN_3", "GFL99"]'), ["SPOOLMAN_3", "GFL99"])
        self.assertEqual(sf.split_list(["SPOOLMAN_3"]), ["SPOOLMAN_3"])
        self.assertEqual(sf.option_in_gcode(GCODE.splitlines(), sf.FILAMENT_IDS), ["SPOOLMAN_3", "GFL99"])
        self.assertIsNone(sf.filament_of_preset("GFL99"))
        self.assertIsNone(sf.filament_of_preset("SPOOLMAN_x"))

    def test_tools_map_to_spools_by_filament(self):
        spools = [spool(7, 3), spool(8, 4)]
        self.assertEqual(sf.spools_by_tool(["SPOOLMAN_4", "GFL99", "SPOOLMAN_3"], spools), {0: 8, 2: 7})

    def test_inject_after_filament_start_and_tool_changes(self):
        lines, inserted = sf.add_active_spool(GCODE.splitlines(keepends=True), {0: 7, 1: 9}, sf.DEFAULT_MACRO)
        text = "".join(lines)
        self.assertEqual(inserted, [(0, 7), (1, 9), (0, 7)])
        self.assertIn("; filament start gcode\n; >>> spoolman active spool\nSET_ACTIVE_SPOOL ID=7\n", text)
        self.assertIn("T1\n; >>> spoolman active spool\nSET_ACTIVE_SPOOL ID=9\n", text)

    def test_inject_without_markers_goes_before_first_layer(self):
        lines, inserted = sf.add_active_spool(["G28\n", ";LAYER_CHANGE\n", "G1 Z0.2\n"], {0: 7}, "SPOOL {id}")
        self.assertEqual(
            lines, ["G28\n", sf.BLOCK_BEGIN + "\nSPOOL 7\n" + sf.BLOCK_END + "\n", ";LAYER_CHANGE\n", "G1 Z0.2\n"]
        )
        self.assertEqual(inserted, [(0, 7)])

    def test_inject_is_idempotent(self):
        lines, _ = sf.add_active_spool(GCODE.splitlines(keepends=True), {0: 7}, sf.DEFAULT_MACRO)
        again, inserted = sf.add_active_spool(lines, {0: 7}, sf.DEFAULT_MACRO)
        self.assertEqual(inserted, [])
        self.assertEqual(again, lines)

    def test_crlf_kept(self):
        lines, _ = sf.add_active_spool(["; filament start gcode\r\n", "G1\r\n"], {0: 7}, sf.DEFAULT_MACRO)
        self.assertTrue(all(line.endswith("\r\n") for line in "".join(lines).splitlines(keepends=True)))

    def test_clean_macro(self):
        self.assertEqual(sf.clean_macro("  MY_SPOOL S={id}\nG28"), "MY_SPOOL S={id}")
        self.assertEqual(sf.clean_macro("SET_ACTIVE_SPOOL"), sf.DEFAULT_MACRO)
        self.assertEqual(sf.clean_macro(""), sf.DEFAULT_MACRO)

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
            self.assertEqual(sf.add_active_spool_to_file(path, spoolman, sf.DEFAULT_MACRO), [(0, 2), (0, 2)])
            self.assertIn("SET_ACTIVE_SPOOL ID=2", path.read_text())
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["print.gcode"])

    def test_file_without_spoolman_profiles_untouched(self):
        spoolman = FakeSpoolman([])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "print.gcode"
            path.write_text("; filament start gcode\n; filament_ids = GFL99\n")
            self.assertEqual(sf.add_active_spool_to_file(path, spoolman, sf.DEFAULT_MACRO), [])
            self.assertEqual(spoolman.data, [])


class SharedProfiles(Base):
    def setUp(self):
        super().setUp()
        self.spoolman = FakeSpoolman(
            [
                filament(4, "JAYO", "Black", "PLA+", profile='"JAYO PLA+"'),
                filament(7, "JAYO", "Red", "PLA+", profile='"JAYO PLA+"'),
                filament(9, "eSun", "Black", "PLA+"),
            ]
        )

    def test_filaments_with_same_profile_share_one(self):
        report = self.syncer().sync()
        self.assertEqual(sorted(report.created), ["JAYO PLA+", "eSun Black"])
        p = self.profile("JAYO PLA+")
        self.assertEqual(p["filament_id"], "SPOOLMAN_4")
        self.assertEqual(p["filament_type"], ["PLA"])
        self.assertIn(sf.SHARE_FIELD, report.fields_added)

    def test_saved_edit_goes_to_every_member(self):
        self.syncer().sync()
        path = self.profiles / "JAYO PLA+.json"
        p = json.loads(path.read_text())
        p["nozzle_temperature"] = ["205"]
        path.write_text(json.dumps(p))
        self.syncer().push_saved("JAYO PLA+")
        self.assertEqual(sorted(fid for fid, _ in self.spoolman.patches), [4, 7])

    def test_leaving_the_group_splits_the_profile(self):
        self.syncer().sync()
        self.spoolman.data[1]["filament"]["extra"][sf.SHARE_FIELD] = '""'
        report = self.syncer().sync()
        self.assertEqual(report.created, ["JAYO Red"])
        self.assertTrue((self.profiles / "JAYO PLA+.json").exists())

    def test_ungrouping_everything_removes_the_shared_profile(self):
        self.syncer().sync()
        for spool in self.spoolman.data:
            spool["filament"]["extra"][sf.SHARE_FIELD] = '""'
        report = self.syncer().sync()
        self.assertEqual(report.removed, ["JAYO PLA+"])
        self.assertFalse((self.profiles / "JAYO PLA+.json").exists())

    def test_spool_follows_slot_colour_within_the_group(self):
        black = {"id": 4, "color_hex": "000000", "extra": {sf.SHARE_FIELD: '"JAYO PLA+"'}}
        red = {"id": 7, "color_hex": "FF0000", "extra": {sf.SHARE_FIELD: '"JAYO PLA+"'}}
        spools = [
            {"id": 40, "filament": black, "last_used": "2026-12-11T10:00:00"},
            {"id": 70, "filament": red, "last_used": "2026-12-01T10:00:00"},
        ]
        self.assertEqual(sf.spools_by_tool(["SPOOLMAN_4"], spools, ["#ff0000"]), {0: 70})
        self.assertEqual(sf.spools_by_tool(["SPOOLMAN_4"], spools, ["#00FF00"]), {0: 40})  # no match: last used
        self.assertEqual(sf.spools_by_tool(["SPOOLMAN_4"], spools), {0: 40})


class SpoolProfiles(Base):
    """One profile per spool, named with the filament left, picked straight from OrcaSlicer's list."""

    def setUp(self):
        super().setUp()
        black = filament(4, "JAYO", "Black", "PLA+", profile='"JAYO PLA+"')
        red = filament(7, "JAYO", "Red", "PLA+", profile='"JAYO PLA+"')
        red["color_hex"] = "FF0000"
        self.spoolman = FakeSpoolman([])
        self.spoolman.data = [
            {"id": 4, "archived": False, "remaining_weight": 531.1, "filament": black},
            {"id": 7, "archived": False, "remaining_weight": 378.6, "filament": copy.deepcopy(red)},
            {"id": 18, "archived": False, "remaining_weight": 1100.0, "filament": copy.deepcopy(red)},
        ]
        self.renames = []

    def syncer(self, rename_ok=True):
        def rename_live(old, new):
            self.renames.append((old, new))
            return rename_ok

        return sf.Syncer(self.spoolman, catalog(), self.profiles, self.state, rename_live=rename_live, per_spool=True)

    def test_names(self):
        spool = {
            "id": 4,
            "remaining_weight": 531.1,
            "filament": {"name": "Black", "material": "PLA+", "vendor": {"name": "JAYO"}},
        }
        self.assertEqual(sf.spool_preset_name(spool), "JAYO PLA+ Black · 550 g")
        spool["filament"]["name"], spool["remaining_weight"] = "ePLA+HS White", 0.0
        self.assertEqual(sf.spool_preset_name(spool), "JAYO ePLA+HS White · 0 g")
        spool["filament"]["name"], spool["remaining_weight"] = "JAYO Black", None
        self.assertEqual(sf.spool_preset_name(spool), "PLA+ JAYO Black")

    def test_no_spoolman_ids_in_names(self):
        for name in self.syncer().sync().created:
            self.assertNotRegex(name, r"#\d|Spoolman")  # no duplicates here, so no ids

    def test_spools_with_the_same_name_get_their_id(self):
        # Two red spools with 1100 g left: only those two get the spool id, and keep it.
        self.spoolman.data[1]["remaining_weight"] = 1090.0
        self.syncer().sync()
        self.assertEqual(self.profile("JAYO PLA+ Red #7 · 1100 g")["filament_id"], "SPOOLMAN_S7")
        self.assertEqual(self.profile("JAYO PLA+ Red #18 · 1100 g")["filament_id"], "SPOOLMAN_S18")
        self.assertTrue((self.profiles / "JAYO PLA+ Black · 550 g.json").exists())
        self.assertEqual(self.syncer().sync(live=True).renamed, [])

    def test_system_preset_name_is_not_taken(self):
        targets = sf.unique_names([sf.Target("3", "Generic PLA", "SPOOLMAN_3", {}, [])], {"Generic PLA"})
        self.assertEqual(targets[0].name, "Generic PLA #3")

    def test_one_profile_per_spool(self):
        report = self.syncer().sync()
        self.assertEqual(
            sorted(report.created), ["JAYO PLA+ Black · 550 g", "JAYO PLA+ Red · 1100 g", "JAYO PLA+ Red · 400 g"]
        )
        p = self.profile("JAYO PLA+ Red · 400 g")
        self.assertEqual(p["filament_id"], "SPOOLMAN_S7")
        self.assertEqual(p["default_filament_colour"], ["#FF0000"])
        self.assertEqual(p["filament_settings_id"], ["JAYO PLA+ Red · 400 g"])

    def test_grams_change_renames_only_when_live(self):
        self.syncer().sync()
        self.spoolman.data[1]["remaining_weight"] = 300.2
        report = self.syncer().sync()  # startup sync: the app can't follow a rename
        self.assertEqual((report.renamed, report.changed), ([], False))
        self.assertEqual(self.renames, [])
        report = self.syncer().sync(live=True)
        self.assertEqual(report.renamed, ["JAYO PLA+ Red · 400 g → JAYO PLA+ Red · 300 g"])
        self.assertEqual(self.renames, [("JAYO PLA+ Red · 400 g", "JAYO PLA+ Red · 300 g")])
        self.assertFalse((self.profiles / "JAYO PLA+ Red · 400 g.json").exists())
        self.assertEqual(self.profile("JAYO PLA+ Red · 300 g")["filament_settings_id"], ["JAYO PLA+ Red · 300 g"])
        self.assertEqual(self.syncer().sync(live=True).changed, False)

    def test_stale_names_are_counted_for_the_startup_hint(self):
        self.syncer().sync()
        self.spoolman.data[1]["remaining_weight"] = 300.2
        self.spoolman.data[2]["remaining_weight"] = 700.0
        self.assertEqual(self.syncer().sync().stale, 2)

    def test_rename_the_app_refuses_keeps_the_old_name(self):
        self.syncer().sync()
        self.spoolman.data[1]["remaining_weight"] = 300.2
        report = self.syncer(rename_ok=False).sync(live=True)
        self.assertEqual(report.renamed, [])
        self.assertTrue((self.profiles / "JAYO PLA+ Red · 400 g.json").exists())
        self.assertFalse((self.profiles / "JAYO PLA+ Red · 300 g.json").exists())

    def test_small_use_keeps_the_name(self):
        self.syncer().sync()
        self.spoolman.data[1]["remaining_weight"] = 390.0
        self.assertFalse(self.syncer().sync(live=True).changed)

    def test_edit_of_one_spool_reaches_its_siblings(self):
        self.syncer().sync()
        path = self.profiles / "JAYO PLA+ Red · 400 g.json"
        p = json.loads(path.read_text())
        p["nozzle_temperature"] = ["205"]
        path.write_text(json.dumps(p))
        report = self.syncer().sync()
        self.assertEqual(sorted(fid for fid, _ in self.spoolman.patches), [4, 7])  # the whole shared profile
        self.assertEqual(self.profile("JAYO PLA+ Black · 550 g")["nozzle_temperature"], ["205"])
        self.assertEqual(self.profile("JAYO PLA+ Red · 1100 g")["nozzle_temperature"], ["205"])
        self.assertEqual(self.profile("JAYO PLA+ Red · 400 g")["nozzle_temperature"], ["205"])
        self.assertIn("JAYO PLA+ Black · 550 g", report.updated)

    def test_archived_spool_profile_removed(self):
        self.syncer().sync()
        self.spoolman.data[2]["archived"] = True
        self.assertEqual(self.syncer().sync().removed, ["JAYO PLA+ Red · 1100 g"])

    def test_spool_profile_names_its_spool_in_gcode(self):
        spools = [
            {"id": 7, "filament": {"id": 7}, "last_used": "2026-12-11T10:00:00"},
            {"id": 18, "filament": {"id": 7}},
        ]
        self.assertEqual(sf.spools_by_tool(["SPOOLMAN_S18", "GFL99", "SPOOLMAN_7"], spools), {0: 18, 2: 7})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "print.gcode"
            path.write_text(GCODE.replace("SPOOLMAN_3;GFL99", "SPOOLMAN_S18"))
            fake = type("S", (), {"spools": lambda _self: spools})()
            self.assertEqual(set(sf.add_active_spool_to_file(path, fake, sf.DEFAULT_MACRO)), {(0, 18)})
            self.assertIn("SET_ACTIVE_SPOOL ID=18\n", path.read_text())
