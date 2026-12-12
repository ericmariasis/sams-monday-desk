"""Offline preparation checks. The live rehearsal checks the full pinned dataset."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import contest_fixtures as fixtures


def digest(value):
    return hashlib.sha256(value).hexdigest()


class VerifiedFixtures(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.files = {"data/incoming/Product.csv": b"uid,name\nP1,Basket\n",
                      "data/basket/recipe.csv": b"item,qty\nBOX,2\n"}
        pins = {name: digest(content) for name, content in self.files.items()}
        mocks = [
            patch.object(fixtures, "OUTPUT_SHA256", pins),
            patch.object(fixtures, "fetch_verified", return_value=self.root / "raw"),
            patch.object(fixtures, "make_outputs", return_value=dict(self.files)),
        ]
        _, self.fetch, self.generate = [p.start() for p in mocks]
        for p in mocks:
            self.addCleanup(p.stop)

    def test_fresh_warm_and_repair(self):
        self.assertEqual(fixtures.prepare_contest_data(self.root), self.root / "data")
        self.fetch.assert_called_once_with(self.root / ".contest-cache")
        self.generate.assert_called_once_with(self.root / "raw")
        for name, content in self.files.items():
            self.assertEqual((self.root / name).read_bytes(), content)
        fixtures.prepare_contest_data(self.root)
        self.assertEqual(self.fetch.call_count, 2)
        self.assertEqual(self.generate.call_count, 1)
        name = "data/incoming/Product.csv"
        (self.root / name).write_bytes(b"changed data")
        fixtures.prepare_contest_data(self.root)
        self.assertEqual((self.root / name).read_bytes(), self.files[name])
        self.assertEqual(self.generate.call_count, 2)

    def test_reject_changed_output_before_installing_any_file(self):
        self.generate.return_value["data/basket/recipe.csv"] = b"not the expected recipe"
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            fixtures.prepare_contest_data(self.root)
        self.assertFalse((self.root / "data").exists())

    def test_unverified_cache_never_reaches_generator_even_if_outputs_exist(self):
        fixtures.prepare_contest_data(self.root)
        self.fetch.side_effect = ValueError("Upstream checksum mismatch")
        with self.assertRaisesRegex(ValueError, "Upstream checksum"):
            fixtures.prepare_contest_data(self.root)
        self.assertEqual(self.generate.call_count, 1)

    def test_only_expected_files_installed(self):
        self.generate.return_value["data/extra.csv"] = b"unexpected"
        with self.assertRaisesRegex(ValueError, "file list"):
            fixtures.prepare_contest_data(self.root)
        self.assertFalse((self.root / "data").exists())


class Serialization(unittest.TestCase):
    def test_utf8_csv_quotes_and_lf(self):
        self.assertEqual(fixtures.csv_bytes(["name","unit"],[["A, B", "Each"]]), b'name,unit\n"A, B",Each\n')

    def test_generated_inventory_excludes_weather_and_crew_records(self):
        self.assertEqual(len(fixtures.OUTPUT_SHA256), 14)
        self.assertTrue(all(n.startswith("data/") and n.endswith(".csv") for n in fixtures.OUTPUT_SHA256))
        self.assertFalse(any("weather" in n or "inspection" in n for n in fixtures.OUTPUT_SHA256))

if __name__ == "__main__":
    unittest.main()
