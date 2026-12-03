"""Run: python -m unittest tests.test_data (no downloads needed)."""
import random
import unittest

import pandas as pd

from semantiguard import mutate
from semantiguard.data import drop_leaks, skeleton, split_of
from semantiguard.normalize import normalize

PAYLOAD = "select name from users where role = 'admin' union select 1"


class DatasetRules(unittest.TestCase):
    def test_every_family_changes_the_payload(self):
        self.assertEqual(len(mutate.FAMILIES), 12)
        for name, family in mutate.FAMILIES.items():
            self.assertNotEqual(family(PAYLOAD, random.Random(1)), PAYLOAD, name)

    def test_normalisation_reverses_encoding_tricks(self):
        for name in ("url", "double_url", "unicode_fullwidth", "inline_comment", "case_alternation", "whitespace",
                     "mysql_comment"):
            changed = mutate.FAMILIES[name](PAYLOAD, random.Random(1))
            self.assertEqual(normalize(changed), PAYLOAD, name)

    def test_held_out_families_are_never_in_training(self):
        self.assertFalse(set(mutate.HELD_OUT) & set(mutate.SEEN))

    def test_number_and_encoding_variants_share_a_split(self):
        self.assertEqual(skeleton("1 OR 7=7"), skeleton("1%20or%209%3D9"))
        self.assertEqual(split_of(skeleton("a 1"), 3), split_of(skeleton("A 22"), 3))

    def test_text_seen_in_training_is_removed_from_test(self):
        df = pd.DataFrame({"query": ["A b", "a%20b", "c", "c"], "label": [1, 1, 0, 1],
                           "split": ["train", "test", "val", "test"]})
        self.assertEqual(drop_leaks(df)["query"].tolist(), ["A b"])


if __name__ == "__main__":
    unittest.main()
