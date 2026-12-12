"""Registry regeneration must never free a UID.

The registry is the only place a removed object's UID is remembered. If
`--update-registry` rebuilt the registry from the current CSVs alone, a removed
UID would disappear and a later import could reuse it, breaking saved user
objects that still point at it.
"""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "validate_catalog", ROOT / "scripts" / "validate_catalog.py"
)
validate_catalog = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validate_catalog)


class RegistryRetirementTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        catalog = Path(self.tmp.name) / "catalog"
        catalog.mkdir()
        self.registry = catalog / "uid-registry.json"
        (catalog / "nebulae.csv").write_text(
            "UID,ID,Primary_Name,Other_Names\nN1,CE-N-1,One,-\n",
            encoding="utf-8",
        )
        self.registry.write_text(
            json.dumps(
                {
                    "version": 2,
                    "datasets": {
                        "nebulae": {
                            "N1": {"id": "CE-N-1", "name": "One"},
                            "N2": {"id": "CE-N-2", "name": "Two"},
                        }
                    },
                    "retired": {
                        "G1": {
                            "dataset": "galaxies",
                            "merged_into": "SC1",
                            "date": "2026-01-01",
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        self.patches = [
            patch.object(validate_catalog, "CATALOG", str(catalog)),
            patch.object(validate_catalog, "REGISTRY", str(self.registry)),
            patch.object(validate_catalog, "ALIASES", str(catalog / "uid-aliases.json")),
        ]
        for item in self.patches:
            item.start()
        self.addCleanup(self._stop_patches)

    def _stop_patches(self):
        for item in reversed(self.patches):
            item.stop()

    def test_a_uid_missing_from_the_csv_moves_to_retired(self):
        self.assertTrue(validate_catalog.update_registry([]))

        written = json.loads(self.registry.read_text(encoding="utf-8"))
        self.assertEqual(sorted(written["datasets"]["nebulae"]), ["N1"])
        self.assertEqual(written["retired"]["N2"]["dataset"], "nebulae")
        self.assertEqual(written["retired"]["N2"]["reason"], "removed_from_catalog")
        self.assertIn("G1", written["retired"], "existing retired entries are kept")
        self.assertFalse(Path(str(self.registry) + ".tmp").exists())

    def test_validation_errors_leave_the_registry_untouched(self):
        before = self.registry.read_bytes()

        self.assertFalse(validate_catalog.update_registry(["nebulae.csv: UID duplicate"]))

        self.assertEqual(self.registry.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
