"""The single-file plugin scripts/build.py makes from the package."""

import ast
import importlib.util
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build  # noqa: E402

PACKAGE = ROOT / "src" / "spoolman_for_orcaslicer"


class Build(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = build.build(Path(cls.tmp.name) / "spoolman_for_orcaslicer.py")
        cls.text = cls.path.read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_header_is_what_orcaslicer_reads(self):
        block = re.match(r"# /// script\n((?:# .*\n)+)# ///\n", self.text)
        self.assertIsNotNone(block, "the file must start with a PEP 723 block")
        fields = dict(re.findall(r'^# (\w+) = "(.*)"$', block.group(1), re.M))
        project = (ROOT / "pyproject.toml").read_text()
        version = re.search(r'^version = "(.+)"$', project, re.M).group(1)
        self.assertEqual(fields["name"], "Spoolman for OrcaSlicer")
        self.assertEqual(fields["version"], version)
        self.assertEqual(fields["author"], "Bartek Igielski")
        self.assertTrue(fields["description"])

    def test_has_every_name_of_the_package(self):
        bundle = build.defined_names(ast.parse(self.text))
        for module in PACKAGE.glob("*.py"):
            if module.stem not in build.SKIP:
                missing = build.defined_names(ast.parse(module.read_text())) - bundle
                self.assertFalse(missing, f"{module.name}: {missing}")

    def test_assets_are_inlined(self):
        self.assertNotRegex(self.text, r"\basset\(")
        self.assertIn((PACKAGE / "assets" / "settings.html").read_text().rstrip("\n"), self.text)

    def test_imports_without_orcaslicer(self):
        spec = importlib.util.spec_from_file_location("built_plugin", self.path)
        module = importlib.util.module_from_spec(spec)
        sys.modules["built_plugin"] = module
        try:
            spec.loader.exec_module(module)
        finally:
            del sys.modules["built_plugin"]
        self.assertIsNone(module.orca)
        self.assertEqual(module.ICON_INLINE, (PACKAGE / "assets" / "icon.svg").read_text().rstrip("\n"))

    def test_refuses_a_name_two_modules_define(self):
        trees = {"a": ast.parse("X = 1"), "b": ast.parse("X = 2")}
        with self.assertRaisesRegex(build.BuildError, "X is defined in both"):
            build.check_names(trees)


if __name__ == "__main__":
    unittest.main()
