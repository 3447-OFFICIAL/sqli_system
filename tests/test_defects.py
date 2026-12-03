"""Regression checks for the defects in docs/status_gap_analysis.md. Run: python -m unittest tests.test_defects"""
import unittest

from model.preprocessing import clean_query, extract_features
from model.semantic import IntentMismatchDetector
from model.validation import StructuralIntegrityCheck

DEAD = [6, 7, 8, 9, 22]  # comment and URL-encoding features


class Defects(unittest.TestCase):
    def test_imd_without_baseline_is_silent(self):
        imd = IntentMismatchDetector()
        self.assertFalse(imd.is_anomaly(imd.compute_anomaly_score(None)))

    def test_comment_and_encoding_features_read_raw_text(self):
        for index, raw in zip(DEAD, ["a -- x", "a #", "a /* x */", "a /**/ b", "a%27"]):
            self.assertGreater(extract_features(clean_query(raw), raw)[index], 0, raw)

    def test_rule_filter_has_no_word_part_matches(self):
        check = StructuralIntegrityCheck.validate
        self.assertFalse(check("SELECT * FROM benchmark_results")["is_high_risk"])
        self.assertEqual(check("SELECT * FROM t WHERE address1 = 1")["reasons"], [])

    def test_rule_filter_still_catches_attacks(self):
        check = StructuralIntegrityCheck.validate
        self.assertTrue(check("1 AND benchmark(100,md5(1))")["is_high_risk"])
        self.assertTrue(check("SELECT pg_sleep(5)")["is_high_risk"])
        self.assertIn("Tautological pattern (e.g. 1=1)", check("x' OR 1=1")["reasons"])


if __name__ == "__main__":
    unittest.main()
