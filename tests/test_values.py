"""Values between Spoolman and OrcaSlicer."""

import unittest

from spoolman_for_orcaslicer.values import canonical, encode_extra, first_value


class Values(unittest.TestCase):
    def test_canonical(self):
        self.assertEqual(canonical(["250"]), canonical("250"))
        self.assertEqual(canonical('"; gcode\\n"'), canonical(["; gcode\n"]))
        self.assertEqual(canonical("0.950"), canonical(["0.95"]))

    def test_encode_extra(self):
        self.assertEqual(encode_extra({"field_type": "integer"}, ["225"]), "225")
        self.assertEqual(encode_extra({"field_type": "float"}, ["0.95"]), "0.95")
        self.assertEqual(encode_extra({"field_type": "text"}, ["hello"]), '"hello"')
        self.assertEqual(encode_extra({"field_type": "boolean"}, ["1"]), "true")
        self.assertIsNone(encode_extra({"field_type": "float"}, ["nil"]))

    def test_first_serialized(self):
        self.assertEqual(first_value('"PLA";"PETG"'), "PLA")
        self.assertEqual(first_value("PLA"), "PLA")
        self.assertEqual(first_value('"Generic"'), "Generic")


if __name__ == "__main__":
    unittest.main()
