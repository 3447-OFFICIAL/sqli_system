import unittest

from semantiguard import capture


class CaptureLabels(unittest.TestCase):
    def test_slot_skips_the_trivial_where(self):
        sql = "SELECT ID FROM wp_posts WHERE 1=1 AND wp_posts.ID = 42 ORDER BY ID"
        slots = capture.slots(sql)
        self.assertEqual(slots, [("SELECT ID FROM wp_posts WHERE 1=1 AND wp_posts.ID = ", "42", " ORDER BY ID", "number")])

    def test_string_slot_keeps_quotes_outside(self):
        prefix, original, suffix, kind = capture.slots("SELECT * FROM wp_users WHERE user_login = 'ann' LIMIT 1")[0]
        self.assertEqual((original, kind, suffix), ("ann", "string", "' LIMIT 1"))
        self.assertTrue(prefix.endswith("= '"))

    def test_slots_open_backquoted_rails_columns(self):
        sql = "SELECT `issues`.* FROM `issues` WHERE `issues`.`project_id` = 4 AND `issues`.`subject` = 'x'"
        self.assertEqual([(s[1], s[3]) for s in capture.slots(sql)], [("4", "number"), ("x", "string")])

    def test_injected_value_is_recovered_from_the_executed_statement(self):
        templates = [("SELECT * FROM t WHERE id = ", "1", "", "number"),
                     ("SELECT * FROM t WHERE id = ", "1", " LIMIT 1", "number")]
        self.assertEqual(capture.injected("SELECT * FROM t WHERE id = 1 OR 2=2 LIMIT 1", templates), (1, "1 OR 2=2"))
        self.assertIsNone(capture.injected("SET NAMES utf8mb4", templates))

    def test_only_values_that_can_leave_their_slot_are_attacks(self):
        self.assertFalse(capture.is_attack("8123", "42", "number"))
        self.assertFalse(capture.is_attack("abc", "42", "number"))
        self.assertTrue(capture.is_attack("42 AND SLEEP(1)", "42", "number"))
        self.assertTrue(capture.is_attack("42'", "42", "number"))
        self.assertFalse(capture.is_attack("union select -- text", "ann", "string"))  # inert inside quotes
        self.assertTrue(capture.is_attack("ann' OR 'a'='a", "ann", "string"))
        self.assertFalse(capture.is_attack("42", "42", "number"))

    def test_containment_ignores_the_length_of_the_reference(self):
        found = capture.containment(["or 0=0"], ["select name from users where id = 0 or 0=0 order by name", "zzzz"])
        self.assertAlmostEqual(float(found[0]), 1.0)


if __name__ == "__main__":
    unittest.main()
