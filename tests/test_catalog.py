"""Choosing the system profile a preset starts from."""

import unittest

from spoolman_for_orcaslicer.catalog import closest_system_profile
from spoolman_for_orcaslicer.naming import material_of, without_plus
from spoolman_for_orcaslicer.presets import build_preset

from .helpers import catalog, filament


class ParentChoice(unittest.TestCase):
    def parent(self, vendor, name, material):
        return closest_system_profile(catalog(), {"name": name, "vendor": {"name": vendor}}, material)

    def test_vendor_and_modifier(self):
        self.assertEqual(self.parent("SUNLU", "SUNLU pla matte white", "PLA"), "SUNLU PLA Matte @System")

    def test_compatible_printer_variant_preferred(self):
        self.assertEqual(self.parent("Elegoo", "ELEGOO PLA pro silver", "PLA"), "Elegoo PLA PRO @System")

    def test_generic_fallback_prefers_printer_tuned(self):
        self.assertEqual(self.parent("Geeetech", "Geeetech PLA Marble", "PLA"), "Generic PLA @Elegoo Centauri")

    def test_material_in_parentheses(self):
        self.assertEqual(material_of({"material": "Flexible (TPU)"}), "TPU")
        self.assertEqual(self.parent("Keleidi", "Keleidi TPU 95A", "TPU"), "Generic TPU @System")

    def test_plus_material_falls_back_to_base_type(self):
        self.assertEqual(without_plus("PLA+"), "PLA")
        self.assertEqual(without_plus("PETG Plus"), "PETG")
        self.assertEqual(without_plus("PLA"), "PLA")
        profile, parent = build_preset(
            catalog(), filament(8, "eSun", "PLA+ Bone White", "PLA+"), "P", "SPOOLMAN_1", "2.5.0.0"
        )
        self.assertEqual(parent, "eSUN PLA+ @System")
        self.assertEqual(profile["filament_type"], ["PLA"])
        _, parent = build_preset(catalog(), filament(4, "JAYO", "PLA+ Black", "PLA+"), "P", "SPOOLMAN_1", "2.5.0.0")
        self.assertEqual(parent, "Generic PLA @Elegoo Centauri")

    def test_unknown_material(self):
        self.assertIsNone(self.parent("X", "X Unobtainium", "UNOBTAINIUM"))


if __name__ == "__main__":
    unittest.main()
