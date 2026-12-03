"""Run: python -m unittest tests.test_ast"""
import unittest

from semantiguard.ast_features import NAMES, features


def named(query):
    return dict(zip(NAMES, features(query)))


class SyntaxTreeFeatures(unittest.TestCase):
    def test_nineteen_features(self):
        self.assertEqual(len(NAMES), 19)
        self.assertEqual(len(features("")), 19)

    def test_known_query(self):
        f = named("SELECT * FROM a LEFT JOIN b ON a.id = b.id WHERE x IN (SELECT y FROM c) ORDER BY 1")
        for flag in ("has_select", "has_from", "has_join", "has_where", "has_order_by", "has_wildcard"):
            self.assertEqual(f[flag], 1.0, flag)
        self.assertEqual((f["has_union"], f["subquery_depth"], f["distinct_tables"]), (0.0, 1.0, 3.0))

    def test_obfuscated_union_has_same_structure_as_plain(self):
        plain = named("1' union select table_name from information_schema.tables -- ")
        hidden = named("1'/**/UnIoN%2F%2A%2A%2FSeLeCt/**/table_name/**/FrOm/**/information_schema.tables -- ")
        for key in ("has_union", "has_select", "has_from", "union_count", "has_schema_token"):
            self.assertEqual(plain[key], hidden[key], key)
        self.assertEqual(plain["union_count"], 1.0)
        self.assertGreater(hidden["comment_ratio"], plain["comment_ratio"])

    def test_broken_input_does_not_raise(self):
        self.assertEqual(len(features("'\")) ((( \x00 /*")), 19)


if __name__ == "__main__":
    unittest.main()
