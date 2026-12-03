"""Run: python -m unittest tests.test_intent (no model download needed)."""
import unittest

from semantiguard.sqlbert import ADVERSARIAL, INTENTS, SUPER, intent


class IntentLabels(unittest.TestCase):
    def test_taxonomy_size(self):
        self.assertEqual((len(INTENTS), len(set(INTENTS)), len(SUPER), len(ADVERSARIAL)), (23, 23, 5, 9))

    def test_dataset_label_decides_the_side(self):
        for query in ("SELECT * FROM t WHERE a = 1", "union street", "x' or 1=1 --"):
            self.assertNotIn(intent(query, 0), ADVERSARIAL, query)
            self.assertIn(intent(query, 1), ADVERSARIAL, query)

    def test_known_examples(self):
        cases = [("select a from t join u on 1", 0, "join_select"), ("union street", 0, "plain_value"),
                 ("1' union select 2 -- ", 1, "union_injection"), ("1 and sleep(5)", 1, "time_delay"),
                 ("INSERT INTO t VALUES ('x'' or 1=1')", 1, "stored_injection")]
        for query, label, name in cases:
            self.assertEqual(INTENTS[intent(query, label)], name, query)


if __name__ == "__main__":
    unittest.main()
