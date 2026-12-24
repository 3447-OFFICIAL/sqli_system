"""The stacked-query rows and the promotion gate. Run: python -m unittest tests.test_stacked (no model needed)."""
import unittest

import numpy as np
import pandas as pd

from semantiguard import gate, stacked
from semantiguard.normalize import normalize


def base():
    rows = []
    for split in ("train", "val", "test"):
        for i in range(40):
            rows.append({"query": f"select c{i} from {split}_t where id = {i}", "label": 0, "category": "benign",
                         "source": "generated", "group": f"{split}{i}", "split": split, "eval_set": "main"})
    return pd.DataFrame(rows)


class Stacked(unittest.TestCase):
    def setUp(self):
        self.before = base()
        self.after = stacked.add(self.before, seed=0, attacks=300, benign=200)
        self.new = self.after.iloc[len(self.before):]

    def test_existing_rows_are_untouched_and_new_ones_have_their_own_eval_set(self):
        pd.testing.assert_frame_equal(self.after.iloc[:len(self.before)], self.before)
        self.assertEqual(set(self.new.eval_set), {"stacked"})
        self.assertEqual(set(self.new.label), {0, 1})
        self.assertEqual(set(self.new.split), {"train", "val", "test"})

    def test_some_verbs_are_never_trained_on(self):
        seen = self.new[self.new.split != "test"]["query"].str.lower()
        self.assertFalse(seen.str.contains(r"\b(?:truncate|shutdown|rename|revoke)\b").any())
        tested = self.new[self.new.split == "test"]["query"].str.lower()
        self.assertTrue(tested.str.contains("truncate").any())

    def test_no_text_crosses_splits_and_no_gate_statement_is_trained_on(self):
        keys = self.after["query"].map(normalize)
        self.assertEqual(keys.groupby(keys).size().max(), 1)
        gate_keys = {normalize(q) for q in gate.ATTACKS + gate.BENIGN}
        self.assertFalse(gate_keys & set(keys))


class Gate(unittest.TestCase):
    def test_it_lists_every_miss_and_every_wrong_refusal(self):
        self.assertEqual(gate.failures(lambda qs: np.array([float(q in gate.ATTACKS) for q in qs])), [])
        self.assertEqual(len(gate.failures(lambda qs: np.zeros(len(qs)))), len(gate.ATTACKS))
        self.assertEqual(len(gate.failures(lambda qs: np.ones(len(qs)))), len(gate.BENIGN))


if __name__ == "__main__":
    unittest.main()
