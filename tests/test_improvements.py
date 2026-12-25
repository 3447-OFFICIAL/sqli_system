"""Unit tests for the improvements: skeleton allow-list, single-pass explain,
long-query chunking, hardened auth, and PyArrow-safe dataset splitting.

Run: python -m unittest tests.test_improvements
"""
import asyncio
import os
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd

from semantiguard import detector, proxy, skeleton, sqlbert


class SkeletonAllowListTests(unittest.TestCase):
    def test_matches_same_shape_with_different_literals_and_list_lengths(self):
        al = skeleton.SkeletonAllowList()
        self.assertTrue(al.add("SELECT id, name FROM users WHERE role = 'admin' AND id IN (1, 2, 3)", "/users"))
        self.assertTrue(al.allow("SELECT id, name FROM users WHERE role = 'editor' AND id IN (9)", "/users"))
        self.assertFalse(al.allow("SELECT id, email FROM users WHERE role = 'editor' AND id IN (9)", "/users"))

    def test_rejects_high_risk_and_malformed_queries(self):
        al = skeleton.SkeletonAllowList()
        risky = [
            "SELECT * FROM users WHERE id = 1 UNION SELECT password FROM admins",
            "SELECT * FROM users WHERE id = 1; DROP TABLE users",
            "SELECT * FROM users WHERE id = 1 AND SLEEP(5)",
            "SELECT * FROM users WHERE name = 'admin' -- comment",
            "SELECT * FROM users WHERE name = 'unbalanced",
            "SELECT * FROM users WHERE name = 'a' /* inline */",
        ]
        for q in risky:
            self.assertFalse(al.add(q, "/users"), f"Should reject adding: {q}")
            self.assertFalse(al.allow(q, "/users"), f"Should reject allowing: {q}")

    def test_a_constant_comparison_keeps_its_values(self):
        for learned, other in [("WHERE 1=0", "WHERE 1=1"), ("WHERE 'a'='b'", "WHERE 'a'='a'"),
                               ("WHERE id = 5 OR 0", "WHERE id = 5 OR 1"), ("WHERE (2) < (1)", "WHERE (1) < (2)"),
                               ("WHERE 5 BETWEEN 1 AND 2", "WHERE 5 BETWEEN 1 AND 9"),
                               ("WHERE 1 IN (0)", "WHERE 1 IN (0, 1)"), ("WHERE 1 NOT IN (1)", "WHERE 1 NOT IN (1, 2)"),
                               ("WHERE id = 5 OR 2-2", "WHERE id = 5 OR 2-1")]:
            al = skeleton.SkeletonAllowList().fit([f"SELECT * FROM users {learned}"])
            with self.subTest(other=other):
                self.assertTrue(al.allow(f"SELECT * FROM users {learned}"))
                self.assertFalse(al.allow(f"SELECT * FROM users {other}"))

    def test_a_constant_is_never_ignored_wherever_it_sits(self):
        for template in ["SELECT * FROM t WHERE {} FOR UPDATE", "SELECT * FROM a JOIN b ON {} LEFT JOIN c ON a.x = c.x",
                         "SELECT * FROM (SELECT * FROM t WHERE {}) AS x", "SELECT * FROM t WHERE id IN (SELECT a FROM u WHERE {})",
                         "SELECT IF({}, a, b) FROM t", "SELECT * FROM t WHERE {} WINDOW w AS (PARTITION BY a)"]:
            al = skeleton.SkeletonAllowList().fit([template.format("1=0")])
            with self.subTest(template=template):
                self.assertTrue(al.allow(template.format("1=0")))
                self.assertFalse(al.allow(template.format("1=1")))

    def test_column_values_vary_in_the_usual_places(self):
        al = skeleton.SkeletonAllowList().fit(
            ["UPDATE t SET a = 'x', b = -1 WHERE t.c LIKE 'p%' AND d NOT IN ('a', 'b') LIMIT 5, 10",
             "INSERT INTO t (a, b) VALUES (1, 'x')"])
        self.assertTrue(al.allow(
            "UPDATE t SET a = 'yy', b = -22 WHERE t.c LIKE 'q%' AND d NOT IN ('z') LIMIT 20, 30"))
        self.assertTrue(al.allow("INSERT INTO t (a, b) VALUES (2, 'other')"))

    def test_a_value_of_another_kind_is_another_shape(self):
        al = skeleton.SkeletonAllowList().fit(["SELECT a FROM t WHERE col = 'x'", "SELECT a FROM t WHERE id = 5",
                                               "SELECT a FROM t WHERE k IN ('a', 'b')"])
        for other in ["col = 0", "col = true", "col = 0x0", "col = -'x'", 'col = "col"', 'id = "id"',
                      "k IN ('a', 0)", "col = '\\' OR 1=1 -- '", "col = '\ufffd'"]:
            with self.subTest(other=other):
                self.assertFalse(al.allow(f"SELECT a FROM t WHERE {other}"))
        self.assertTrue(al.allow("SELECT a FROM t WHERE k IN ('z')"))
        self.assertTrue(al.allow("SELECT a FROM t WHERE id = -7"))

    def test_ordinary_values_still_vary(self):
        al = skeleton.SkeletonAllowList().fit(["SELECT a FROM t WHERE 1=1 AND id = 5 AND n BETWEEN 1 AND 2"])
        self.assertTrue(al.allow("SELECT a FROM t WHERE 1=1 AND id = 9 AND n BETWEEN 3 AND 40"))

    def test_a_crafted_statement_cannot_stall_the_check(self):
        for sql in ["SELECT a FROM t WHERE b = '" + "\\'" * 20000 + "'",
                    'SELECT a FROM t WHERE b = 1 AND c = "' + '\\"' * 20000]:
            start = time.perf_counter()
            skeleton.query_shape(sql)
            self.assertLess(time.perf_counter() - start, 1.0)

    def test_doubled_quotes_and_negative_ranges_still_vary(self):
        al = skeleton.SkeletonAllowList().fit(["SELECT a FROM t WHERE name = 'O''Reilly'",
                                               "SELECT a FROM t WHERE n BETWEEN -10 AND 10"])
        self.assertTrue(al.allow("SELECT a FROM t WHERE name = 'D''Angelo'"))
        self.assertTrue(al.allow("SELECT a FROM t WHERE name = 'Smith'"))
        self.assertTrue(al.allow("SELECT a FROM t WHERE n BETWEEN -20 AND 20"))
        self.assertFalse(al.allow("SELECT a FROM t WHERE n BETWEEN -20 AND 20 OR 1"))

    def test_save_and_load_roundtrip(self):
        al = skeleton.SkeletonAllowList().fit(["SELECT a FROM t WHERE id = 1"], ["/items"])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "allow.json")
            al.save(path)
            loaded = skeleton.SkeletonAllowList.load(path)
            self.assertEqual(len(loaded), 1)
            self.assertTrue(loaded.allow("SELECT a FROM t WHERE id = 99", "/items"))

    def test_proxy_allowlist_bypasses_model_safely(self):
        class Broken:
            length_stats = {}

            def score(self, *args):
                raise RuntimeError("model down")

        al = skeleton.SkeletonAllowList().fit(["SELECT name FROM users WHERE id = 5"], ["lookup"])
        guard = proxy.Guard(Broken(), allowlist=al)
        self.assertEqual(
            asyncio.run(guard.blocks("/*sg endpoint=lookup*/ SELECT name FROM users WHERE id = 42")),
            (False, "allowlist"),
        )
        self.assertEqual(
            asyncio.run(guard.blocks("/*sg endpoint=lookup*/ SELECT name FROM users WHERE id = 42 UNION SELECT 1")),
            (True, "model unavailable"),
        )


class DetectorAndChunkingTests(unittest.TestCase):
    def test_explain_calls_sqlbert_encode_once(self):
        probs = np.zeros((1, len(sqlbert.INTENTS)), dtype=np.float32)
        probs[0, 0] = 1.0
        embeds = np.zeros((1, 128), dtype=np.float32)
        profiles = MagicMock()
        profiles.score.return_value = (
            np.array([0.1], dtype=np.float32),
            np.array([0.2], dtype=np.float32),
            np.array([0.5], dtype=np.float32),
        )
        lgbm = MagicMock()
        lgbm.predict_proba.return_value = np.array([[0.9, 0.1]], dtype=np.float32)

        det = detector.Detector(MagicMock(), MagicMock(), profiles, lgbm, {}, 0.1)
        ctx = np.zeros(12, dtype=np.float32)
        with patch.object(sqlbert, "encode", return_value=(probs, embeds)) as mock_encode:
            out = det.explain("SELECT 1", "unknown", ctx)
        self.assertEqual(mock_encode.call_count, 1)
        self.assertIn("probability", out)
        self.assertIn("intents", out)

    def test_window_chunks_cover_tail_tokens(self):
        ids = list(range(300))
        chunks = sqlbert._window_chunks(ids, max_len=128, stride=64)
        self.assertGreater(len(chunks), 1)
        self.assertEqual(chunks[0][0], 0)
        self.assertEqual(chunks[-1][-1], 299)
        self.assertTrue(all(len(c) <= 126 for c in chunks))


class AuthAndDatasetTests(unittest.TestCase):
    def test_auth_hashes_passwords_and_verifies_tokens(self):
        from api import auth

        user_record = next(iter(auth.FAKE_USERS_DB.values()))
        self.assertIn("password_hash", user_record)
        self.assertNotIn("password", user_record)
        password = os.getenv("AEGIS_ADMIN_PASSWORD") or auth._admin_password
        self.assertTrue(auth.authenticate_user(user_record["username"], password))
        self.assertFalse(auth.authenticate_user(user_record["username"], "wrong-password"))
        token = auth.create_access_token({"sub": user_record["username"]})
        self.assertIsNotNone(auth.verify_token(token))
        self.assertIsNone(auth.verify_token("invalid.token.value"))

    def test_dataset_split_handles_pyarrow_strings(self):
        from model.dataset import get_train_test_split

        df = pd.DataFrame({
            "cleaned_query": pd.Series([f"select {i}" for i in range(20)], dtype="string[pyarrow]"),
            "Label": [0, 1] * 10,
        })
        x_tr, x_te, y_tr, y_te = get_train_test_split(df, test_size=0.2, random_state=42)
        self.assertEqual(len(x_tr) + len(x_te), 20)
        self.assertEqual(len(y_tr) + len(y_te), 20)


if __name__ == "__main__":
    unittest.main()
