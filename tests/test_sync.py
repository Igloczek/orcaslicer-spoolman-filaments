"""Syncing spools and filaments with presets."""

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path

from spoolman_for_orcaslicer.config import DEFAULT_MACRO, OURS, SHARE_FIELD
from spoolman_for_orcaslicer.gcode import add_active_spool_to_file, split_list, spools_by_tool
from spoolman_for_orcaslicer.naming import Target, filament_preset_name, spool_preset_name, unique_names
from spoolman_for_orcaslicer.presets import filament_folder, preset_path, read_info
from spoolman_for_orcaslicer.spoolman import Spoolman, SpoolmanError
from spoolman_for_orcaslicer.sync import Syncer, upgrade_state
from spoolman_for_orcaslicer.values import canonical

from .helpers import GCODE, Base, FakeSpoolman, catalog, filament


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
            filament_preset_name([{"id": 9, "name": "PLA @ home", "vendor": {"name": "Acme"}}]), "Acme PLA home"
        )

    def test_new_profiles_have_no_info(self):
        self.syncer().sync()
        self.assertEqual(list(self.files.glob("*.info")), [])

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
        path = self.files / f"{name}.json"
        p = json.loads(path.read_text())
        for key, value in list(p.items()):
            if isinstance(value, str) and key not in OURS:
                p[key] = [canonical(value) if not isinstance(canonical(value), (int, float)) else value]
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
        self.assertEqual(canonical(self.profile(self.NAME)["filament_z_hop"]), "nil")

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
        (self.files / f"{self.NAME}.info").write_text(
            "sync_info = \nuser_id = u1\nsetting_id = PCLOUD\nbase_id = \nupdated_time = 100\n"
        )

    def test_update_of_uploaded_profile_is_marked_for_upload(self):
        self.syncer().sync()
        self.uploaded()
        self.spoolman.data[1]["filament"]["density"] = 1.3
        self.syncer().sync()
        info = read_info(self.files / f"{self.NAME}.info")
        self.assertEqual(info["sync_info"], "update")
        self.assertEqual(info["setting_id"], "PCLOUD")
        self.assertGreater(int(info["updated_time"]), 100)

    def test_removed_uploaded_profile_is_deleted_from_cloud(self):
        self.syncer().sync()
        self.uploaded()
        self.spoolman.data[1]["archived"] = True
        report = self.syncer().sync()
        self.assertEqual(report.removed, [self.NAME])
        self.assertFalse((self.files / f"{self.NAME}.json").exists())
        self.assertEqual(read_info(self.files / f"{self.NAME}.info")["sync_info"], "delete")

    def test_removed_profile_written_back_by_orca_is_removed_again(self):
        self.syncer().sync()
        self.spoolman.data[1]["archived"] = True
        self.syncer().sync()
        (self.files / f"{self.NAME}.json").write_text('{"filament_id": "SPOOLMAN_2"}')
        self.assertEqual(self.syncer().sync().removed, [self.NAME])
        self.assertEqual(self.syncer().sync().removed, [])

    def test_renamed_filament_is_renamed_where_the_app_follows(self):
        self.syncer().sync()
        self.uploaded()
        self.spoolman.data[1]["filament"]["name"] = "Geeetech PLA Marble Grey"
        new = self.files / "Geeetech PLA Marble Grey.json"
        self.syncer().sync()  # no running app to follow: the name stays
        self.assertFalse(new.exists())
        syncer = self.syncer()
        syncer.rename_live = lambda old, name: True  # the app took the new profile and deleted the old
        self.assertEqual(syncer.sync(live=True).renamed, [f"{self.NAME} → Geeetech PLA Marble Grey"])
        self.assertTrue(new.exists())
        self.assertFalse((self.files / f"{self.NAME}.json").exists())
        # A new cloud copy; the old one is marked for deletion should the app's delete not have run.
        self.assertFalse(new.with_suffix(".info").exists())
        self.assertEqual(read_info(self.files / f"{self.NAME}.info")["sync_info"], "delete")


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
            name = filament_preset_name([{"id": 5, "name": hostile, "vendor": {"name": ""}}])
            self.assertNotRegex(name, r'[\\/:*?"<>|\x00-\x1f]')
            path = preset_path(self.profiles, name)
            self.assertEqual(path.parent, self.files)
        with self.assertRaises(SpoolmanError):
            preset_path(self.profiles, "../escape")

    def test_users_own_profile_with_the_same_name_is_left_alone(self):
        self.profiles.mkdir(parents=True)
        mine = self.profiles / "Geeetech PLA Marble.json"  # a user preset with a parent: folder root
        mine.write_text('{"name": "mine", "inherits": "Generic PLA @System"}')
        report = self.syncer().sync()
        self.assertEqual(json.loads(mine.read_text())["name"], "mine")
        self.assertTrue(any("not a Spoolman one" in e for e in report.errors))

    def test_credentials_are_sent_but_never_shown(self):
        client = Spoolman("https://me:s3cret@spoolman.test:7912")
        self.assertEqual(client.shown_url, "https://spoolman.test:7912")
        with self.assertRaises(SpoolmanError) as ctx:
            Spoolman("http://me:s3cret@127.0.0.1:9", timeout=1).request("GET", "/api/v1/info")
        self.assertNotIn("s3cret", str(ctx.exception))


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
        self.assertIn(SHARE_FIELD, report.fields_added)

    def test_saved_edit_goes_to_every_member(self):
        self.syncer().sync()
        path = self.files / "JAYO PLA+.json"
        p = json.loads(path.read_text())
        p["nozzle_temperature"] = ["205"]
        path.write_text(json.dumps(p))
        self.syncer().push_saved("JAYO PLA+")
        self.assertEqual(sorted(fid for fid, _ in self.spoolman.patches), [4, 7])

    def test_leaving_the_group_splits_the_profile(self):
        self.syncer().sync()
        self.spoolman.data[1]["filament"]["extra"][SHARE_FIELD] = '""'
        report = self.syncer().sync()
        self.assertEqual(report.created, ["JAYO Red"])
        self.assertTrue((self.files / "JAYO PLA+.json").exists())

    def test_ungrouping_everything_removes_the_shared_profile(self):
        self.syncer().sync()
        for spool in self.spoolman.data:
            spool["filament"]["extra"][SHARE_FIELD] = '""'
        report = self.syncer().sync()
        self.assertEqual(report.removed, ["JAYO PLA+"])
        self.assertFalse((self.files / "JAYO PLA+.json").exists())

    def test_spool_follows_slot_colour_within_the_group(self):
        black = {"id": 4, "color_hex": "000000", "extra": {SHARE_FIELD: '"JAYO PLA+"'}}
        red = {"id": 7, "color_hex": "FF0000", "extra": {SHARE_FIELD: '"JAYO PLA+"'}}
        spools = [
            {"id": 40, "filament": black, "last_used": "2026-12-11T10:00:00"},
            {"id": 70, "filament": red, "last_used": "2026-12-01T10:00:00"},
        ]
        self.assertEqual(spools_by_tool(["SPOOLMAN_4"], spools, ["#ff0000"]), {0: 70})
        self.assertEqual(spools_by_tool(["SPOOLMAN_4"], spools, ["#00FF00"]), {0: 40})  # no match: last used
        self.assertEqual(spools_by_tool(["SPOOLMAN_4"], spools), {0: 40})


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

        return Syncer(self.spoolman, catalog(), self.profiles, self.state, rename_live=rename_live, per_spool=True)

    def test_names(self):
        spool = {
            "id": 4,
            "remaining_weight": 531.1,
            "filament": {"name": "Black", "material": "PLA+", "vendor": {"name": "JAYO"}},
        }
        self.assertEqual(spool_preset_name(spool), "JAYO PLA+ Black · 550 g")
        spool["filament"]["name"], spool["remaining_weight"] = "ePLA+HS White", 0.0
        self.assertEqual(spool_preset_name(spool), "JAYO ePLA+HS White · 0 g")
        spool["filament"]["name"], spool["remaining_weight"] = "JAYO Black", None
        self.assertEqual(spool_preset_name(spool), "PLA+ JAYO Black")

    def test_no_spoolman_ids_in_names(self):
        for name in self.syncer().sync().created:
            self.assertNotRegex(name, r"#\d|Spoolman")  # no duplicates here, so no ids

    def test_spools_with_the_same_name_get_their_id(self):
        # Two red spools with 1100 g left: only those two get the spool id, and keep it.
        self.spoolman.data[1]["remaining_weight"] = 1090.0
        self.syncer().sync()
        self.assertEqual(self.profile("JAYO PLA+ Red #7 · 1100 g")["filament_id"], "SPOOLMAN_S7")
        self.assertEqual(self.profile("JAYO PLA+ Red #18 · 1100 g")["filament_id"], "SPOOLMAN_S18")
        self.assertTrue((self.files / "JAYO PLA+ Black · 550 g.json").exists())
        self.assertEqual(self.syncer().sync(live=True).renamed, [])

    def test_system_preset_name_is_not_taken(self):
        targets = unique_names([Target("3", "Generic PLA", "SPOOLMAN_3", {}, [])], {"Generic PLA"})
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
        self.assertFalse((self.files / "JAYO PLA+ Red · 400 g.json").exists())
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
        self.assertTrue((self.files / "JAYO PLA+ Red · 400 g.json").exists())
        self.assertFalse((self.files / "JAYO PLA+ Red · 300 g.json").exists())

    def test_small_use_keeps_the_name(self):
        self.syncer().sync()
        self.spoolman.data[1]["remaining_weight"] = 390.0
        self.assertFalse(self.syncer().sync(live=True).changed)

    def test_edit_of_one_spool_reaches_its_siblings(self):
        self.syncer().sync()
        path = self.files / "JAYO PLA+ Red · 400 g.json"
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
        self.assertEqual(spools_by_tool(["SPOOLMAN_S18", "GFL99", "SPOOLMAN_7"], spools), {0: 18, 2: 7})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "print.gcode"
            path.write_text(GCODE.replace("SPOOLMAN_3;GFL99", "SPOOLMAN_S18"))
            fake = type("S", (), {"spools": lambda _self: spools})()
            self.assertEqual(set(add_active_spool_to_file(path, fake, DEFAULT_MACRO)), {(0, 18)})
            self.assertIn("SET_ACTIVE_SPOOL ID=18\n", path.read_text())


class OrcaFolders(Base):
    """OrcaSlicer keeps a user preset without a parent in <filament folder>/base/ and loads that folder
    first: a copy of the same name in the folder root is never loaded. Until 0.2.0 the plugin wrote to
    the root, so its updates never reached OrcaSlicer."""

    NAME = "Geeetech PLA Marble"

    def stray(self, preset, age):
        """A copy of a preset in the folder root, as earlier versions wrote it, `age` seconds old."""
        path = self.profiles / f"{self.NAME}.json"
        path.write_text(json.dumps(preset))
        os.utime(path, (path.stat().st_mtime - age,) * 2)
        return path

    def test_presets_are_written_to_base(self):
        self.syncer().sync()
        self.assertTrue((self.files / f"{self.NAME}.json").exists())
        self.assertEqual(list(self.profiles.glob("*.json")), [])

    def test_edit_saved_in_orca_reaches_spoolman(self):
        self.syncer().sync()
        path = self.files / f"{self.NAME}.json"
        p = json.loads(path.read_text())
        p["filament_z_hop"] = ["0.4"]
        path.write_text(json.dumps(p))
        report = self.syncer().push_saved(self.NAME)
        self.assertEqual(report.pushed, [f"{self.NAME}: filament_z_hop"])

    def test_older_stray_copy_is_removed_and_base_kept(self):
        self.syncer().sync()
        base = self.files / f"{self.NAME}.json"
        built = self.profile(self.NAME)
        stray = self.stray({**built, "nozzle_temperature": ["999"]}, age=60)
        report = self.syncer().sync()
        self.assertFalse(stray.exists())
        self.assertEqual(json.loads(base.read_text()), built)
        self.assertEqual(report.pushed, [])

    def test_newer_stray_copy_replaces_a_stale_base_copy(self):
        self.syncer().sync()
        base = self.files / f"{self.NAME}.json"
        built = self.profile(self.NAME)
        base.write_text(json.dumps({**built, "nozzle_temperature": ["180"]}))  # an older sync's value
        base.with_suffix(".info").write_text(
            "sync_info = \nuser_id = u1\nsetting_id = abc\nbase_id = \nupdated_time = 1\n"
        )
        os.utime(base, (base.stat().st_mtime - 120,) * 2)
        stray = self.stray(built, age=0)
        report = self.syncer().sync()
        self.assertFalse(stray.exists())
        self.assertEqual(self.profile(self.NAME), built)
        self.assertEqual(report.pushed, [])  # the stale value is not taken for an edit
        self.assertEqual(report.updated, [self.NAME])  # OrcaSlicer loads it again
        self.assertEqual(read_info(base.with_suffix(".info"))["sync_info"], "update")

    def test_stray_copy_without_base_copy_moves_with_its_info(self):
        self.syncer().sync()
        built = self.profile(self.NAME)
        (self.files / f"{self.NAME}.json").unlink()
        stray = self.stray(built, age=0)
        stray.with_suffix(".info").write_text("setting_id = abc\n")
        self.syncer().sync()
        self.assertFalse(stray.exists())
        self.assertFalse(stray.with_suffix(".info").exists())
        self.assertEqual(read_info(self.files / f"{self.NAME}.info")["setting_id"], "abc")

    def test_users_preset_in_the_root_is_never_moved(self):
        self.profiles.mkdir(parents=True)
        mine = self.profiles / "Mine.json"
        mine.write_text('{"name": "Mine", "inherits": "Generic PLA @System"}')
        self.syncer().sync()
        self.assertTrue(mine.exists())
        self.assertFalse((self.files / "Mine.json").exists())

    def test_users_base_preset_with_the_same_name_is_left_alone(self):
        self.files.mkdir(parents=True)
        mine = self.files / f"{self.NAME}.json"
        mine.write_text('{"name": "mine", "inherits": ""}')
        report = self.syncer().sync()
        self.assertEqual(json.loads(mine.read_text())["name"], "mine")
        self.assertTrue(any("not a Spoolman one" in e for e in report.errors))

    def test_filament_folder_of_any_user_preset(self):
        user = Path("/data/user/u1")
        self.assertEqual(filament_folder(str(user / "filament" / "X.json"), None), user / "filament")
        self.assertEqual(filament_folder(str(user / "filament" / "base" / "X.json"), None), user / "filament")
        self.assertEqual(filament_folder(str(user / "machine" / "base" / "P.json"), "filament"), user / "filament")
        self.assertEqual(filament_folder(str(user / "process" / "Q.json"), "filament"), user / "filament")


class Upgrade(unittest.TestCase):
    def test_state_from_the_earlier_name_keeps_edits_detectable(self):
        state = {
            "spool:4": {"name": "A", "generated": {"x": ["1"]}, "members": [4, 7]},
            "9": {"name": "B", "removed": True},
        }
        self.assertEqual(
            upgrade_state(state),
            {
                "spool:4": {"name": "A", "built": {"x": ["1"]}, "shares_with": [4, 7]},
                "9": {"name": "B", "removed": True},
            },
        )

    def test_split_list(self):
        self.assertEqual(split_list('["SPOOLMAN_S4", "GFL99"]'), ["SPOOLMAN_S4", "GFL99"])
        self.assertEqual(split_list('"#FF0000";"#00FF00"'), ["#FF0000", "#00FF00"])
        self.assertEqual(split_list(["a", '"b"']), ["a", "b"])
        self.assertEqual(split_list(None), [])


if __name__ == "__main__":
    unittest.main()
