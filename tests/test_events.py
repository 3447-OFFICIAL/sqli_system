"""Observe / strict modes and the decision log. Run: python -m unittest tests.test_events (no MySQL or model)."""
import asyncio
import datetime
import os
import tempfile
import unittest

from semantiguard import events, proxy
from semantiguard.skeleton import SkeletonAllowList


class Attack:
    length_stats = {}

    def score(self, queries, *args):
        return [0.9 if "or 1=1" in queries[0] else 0.1]


class Recorder:
    def __init__(self):
        self.rows = []

    def record(self, **row):
        self.rows.append(row)


class Modes(unittest.TestCase):
    def test_observe_lets_everything_through_and_records_what_it_would_block(self):
        log = Recorder()
        guard = proxy.Guard(Attack(), mode="observe", log=log)
        self.assertEqual(asyncio.run(guard.blocks("select 1 from t where a or 1=1")), (False, "model"))
        row = log.rows[0]
        self.assertEqual((row["verdict"], row["blocked"], row["decided_by"], row["mode"]), (1, False, "model", "observe"))
        self.assertAlmostEqual(row["probability"], 0.9)

    def test_block_mode_is_the_default(self):
        log = Recorder()
        self.assertEqual(asyncio.run(proxy.Guard(Attack(), log=log).blocks("select 1 or 1=1")), (True, "model"))
        self.assertTrue(log.rows[0]["blocked"])

    def test_strict_mode_refuses_shapes_it_has_not_learned(self):
        allow = SkeletonAllowList().fit(["select a from t where id = 1"])
        guard = proxy.Guard(Attack(), allowlist=allow, strict=True)
        self.assertEqual(asyncio.run(guard.blocks("select a from t where id = 9")), (False, "allowlist"))
        self.assertEqual(asyncio.run(guard.blocks("select b from t")), (True, "unknown shape"))

    def test_strict_mode_needs_an_allow_list(self):
        with self.assertRaises(ValueError):
            proxy.Guard(Attack(), strict=True)

    def test_a_broken_log_never_changes_the_verdict(self):
        class Broken:
            def record(self, **row):
                raise OSError("disk full")

        self.assertEqual(asyncio.run(proxy.Guard(Attack(), log=Broken()).blocks("select 1")), (False, "model"))


class Store(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.url = "sqlite:///" + os.path.join(self.folder.name, "log.db").replace("\\", "/")

    def tearDown(self):
        self.folder.cleanup()

    def test_literals_are_removed_unless_asked_for(self):
        sql = """select a from t where name = 'alice' and pin = 4321 and note = "secret \\" text" """
        self.assertEqual(events.redact(sql).strip(), "select a from t where name = ? and pin = ? and note = ?")
        self.assertNotIn("hunter2", events.redact("select 1 where p = 'hunter2"))  # unclosed quote

    def test_rows_are_written_redacted_and_old_ones_expire(self):
        store = events.Store(self.url, retention_days=30)
        old = datetime.datetime.utcnow() - datetime.timedelta(days=31)
        store.write([dict(query="old", timestamp=old), dict(query="new", verdict=1)])
        store.purge()
        rows = store.latest()
        self.assertEqual([r["query"] for r in rows], ["new"])
        self.assertEqual(rows[0]["prediction"], 1)
        store.review(rows[0]["id"], "false_positive")
        self.assertEqual(store.latest()[0]["review"], "false_positive")
        self.assertEqual(store.after(rows[0]["id"]), [])
        with self.assertRaises(ValueError):
            store.review(rows[0]["id"], "allow it")
        store.close()

    def test_the_background_writer_stores_proxy_events_and_counts_drops(self):
        log = events.DecisionLog(events.Store(self.url), capacity=1, start=False)
        log.record(query="select 'x'", verdict=0)
        log.record(query="select 2", verdict=0)
        self.assertEqual(log.dropped, 1)
        log.flush()
        self.assertEqual([r["query"] for r in log.store.latest()], ["select ?"])
        log.store.close()


class Failures(unittest.TestCase):
    def test_a_failed_write_does_not_repeat_the_statement(self):
        store = events.Store("sqlite://")
        with self.assertRaises(Exception) as caught:
            events.Base.metadata.drop_all(store.engine)  # what a broken database answers
            store.write([{"query": "select 'hunter2'"}])
        store.close()
        self.assertNotIn("hunter2", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
