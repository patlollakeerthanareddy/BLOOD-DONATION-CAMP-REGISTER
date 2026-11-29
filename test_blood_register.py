"""Automated test suite (compatible with both pytest and python -m unittest)."""

import os
import tempfile
import unittest

from core import DonorRecord, compute_analytics, find_compatible_donors, validate_record_dict
from repository import SQLiteDonorRepository, bulk_import_file, export_records_file


class TestEligibilityRules(unittest.TestCase):
    def test_exact_lower_boundaries_eligible(self):
        eligible, reasons = DonorRecord.compute_eligibility(18, 50.0, 12.5, 0)
        self.assertTrue(eligible)
        self.assertEqual(reasons, [])

    def test_exact_upper_age_and_cooldown_boundary_eligible(self):
        eligible, reasons = DonorRecord.compute_eligibility(65, 72.0, 14.0, 90)
        self.assertTrue(eligible)
        self.assertEqual(reasons, [])

    def test_underage_deferred(self):
        eligible, reasons = DonorRecord.compute_eligibility(17, 60.0, 14.0, 0)
        self.assertFalse(eligible)
        self.assertTrue(any("Age 17" in r for r in reasons))

    def test_overage_deferred(self):
        eligible, reasons = DonorRecord.compute_eligibility(66, 60.0, 14.0, 0)
        self.assertFalse(eligible)
        self.assertTrue(any("Age 66" in r for r in reasons))

    def test_underweight_and_low_hb_deferred(self):
        eligible, reasons = DonorRecord.compute_eligibility(25, 49.9, 12.4, 120)
        self.assertFalse(eligible)
        self.assertEqual(len(reasons), 2)

    def test_cooldown_violation_deferred(self):
        eligible, reasons = DonorRecord.compute_eligibility(30, 65.0, 14.5, 89)
        self.assertFalse(eligible)
        self.assertTrue(any("Cooldown 89d" in r for r in reasons))


class TestCompatibilityAndRepository(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "test.db")
        self.repo = SQLiteDonorRepository(self.db_path)

    def tearDown(self):
        self.tmp.cleanup()

    def _sample(self, vol_id, bg, hb=14.0, age=25):
        return validate_record_dict(
            {
                "id": vol_id,
                "name": f"Donor {vol_id}",
                "age": age,
                "weight_kg": 65.0,
                "hemoglobin_gdl": hb,
                "blood_group": bg,
                "days_since_last_donation": 120,
                "camp_zone": "North Wing",
                "registered_at": "2026-11-22T10:00:00",
                "eligible": True,
            }
        )

    def test_sqlite_persistence_and_search(self):
        self.repo.add(self._sample("BD-1", "O-"))
        self.repo.add(self._sample("BD-2", "A+"))
        self.assertEqual(self.repo.count(), 2)
        self.assertEqual(len(self.repo.search(blood_group="O-")), 1)
        self.assertEqual(len(self.repo.search(query="BD-2")), 1)

    def test_emergency_compatibility_matching(self):
        records = [
            self._sample("BD-1", "O-", hb=15.0),
            self._sample("BD-2", "A+", hb=14.5),
            self._sample("BD-3", "B+", hb=16.0),
            self._sample("BD-4", "O-", hb=11.0),  # Ineligible (low Hb)
        ]
        o_neg_matches = find_compatible_donors(records, "O-")
        self.assertEqual([r.id for r in o_neg_matches], ["BD-1"])

        ab_pos_matches = find_compatible_donors(records, "AB+")
        self.assertEqual(len(ab_pos_matches), 3)

    def test_analytics_and_roundtrip_export_import(self):
        self.repo.add(self._sample("BD-1", "O+"))
        self.repo.add(self._sample("BD-2", "O-", age=17))  # Deferred
        stats = compute_analytics(self.repo.list_all())
        self.assertEqual(stats["total"], 2)
        self.assertEqual(stats["eligible"], 1)
        self.assertEqual(stats["deferred"], 1)

        csv_out = os.path.join(self.tmp.name, "out.csv")
        export_records_file(csv_out, self.repo.list_all())
        repo2 = SQLiteDonorRepository(os.path.join(self.tmp.name, "test2.db"))
        imported, errors = bulk_import_file(csv_out, repo2)
        self.assertEqual(imported, 2)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
