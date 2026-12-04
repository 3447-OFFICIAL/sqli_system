import unittest

import pandas as pd

from semantiguard import retrain


class ShapeSplits(unittest.TestCase):
    def test_shape_ignores_literal_values_and_list_lengths(self):
        self.assertEqual(retrain.shape("SELECT * FROM t WHERE a LIKE '%x y%' AND b IN (1,2,3)"),
                         retrain.shape("SELECT * FROM t WHERE a LIKE '%O\\'Brien%' AND b IN (7)"))
        self.assertNotEqual(retrain.shape("SELECT a FROM t"), retrain.shape("SELECT b FROM t"))

    def test_a_query_shape_and_its_attacks_never_sit_on_both_sides(self):
        shapes = [f"s{i}" for i in range(60) for _ in range(i % 7 + 1)]
        rows = pd.DataFrame({"shape": shapes, "label": 0})
        attacks = pd.DataFrame({"shape": ["s1", "s2", "s3", "s4", "s5"] * 3, "label": 1})
        frame = pd.concat([rows, attacks], ignore_index=True)
        fold = retrain.folds(frame, k=5, seed=0)
        self.assertEqual(int(frame.assign(fold=fold).groupby("shape").fold.nunique().max()), 1)
        self.assertEqual(sorted(set(fold)), [0, 1, 2, 3, 4])
        attacked = {int(fold[frame["shape"] == s].iloc[0]) for s in ["s1", "s2", "s3", "s4", "s5"]}
        self.assertEqual(len(attacked), 5)

    def test_injected_attacks_keep_the_shape_of_the_statement_they_sit_in(self):
        statements = ["SELECT a FROM t WHERE name = 'ann' ORDER BY a", "SELECT a FROM t WHERE id = 7"]
        made = retrain.injections(statements, ["' OR 'a'='a", "1 OR 1=1", "plain words"], 10)
        self.assertEqual(sorted(made["query"]), ["SELECT a FROM t WHERE id = 1 OR 1=1",
                                                 "SELECT a FROM t WHERE name = '' OR 'a'='a' ORDER BY a"])
        self.assertEqual(set(made["shape"]), {retrain.shape(s) for s in statements})
        self.assertEqual(set(made.label), {1})


if __name__ == "__main__":
    unittest.main()
