import asyncio
import time
import unittest
from types import SimpleNamespace

import numpy as np

from semantiguard import proxy


class Model:
    """Records the context features it is given."""

    length_stats = {}

    def __init__(self, p=0.1):
        self.p, self.calls, self.context, self.broken = p, 0, [], False

    def score(self, queries, endpoints, context):
        if self.broken:
            raise RuntimeError("model down")
        self.calls += 1
        self.context.append(context[0].tolist())
        return np.array([self.p] * len(queries))


def judge(guard, *texts):
    async def run():
        return [await guard.judge(t) for t in texts]

    return asyncio.run(run())


class Stateless(unittest.TestCase):
    def test_untagged_history_never_reaches_the_model(self):
        model = Model(p=0.9)  # every statement is an "attack": the old code then set prior_violation
        guard = proxy.Guard(model, cache_size=0)
        judge(guard, "select 1", "select 2", "select 1")
        self.assertEqual(model.context[0], model.context[2])

    def test_a_tagged_session_keeps_its_history(self):
        model = Model(p=0.9)
        guard = proxy.Guard(model)
        judge(guard, "/*sg session=a*/ select 1", "/*sg session=a*/ select 1")
        self.assertNotEqual(model.context[0], model.context[1])

    def test_session_store_is_bounded(self):
        store = proxy.Bounded(2)
        for key in "abc":
            store[key] = 1
        self.assertEqual(list(store), ["b", "c"])
        store.get("b")
        store["d"] = 1
        self.assertEqual(list(store), ["b", "d"])


class Cache(unittest.TestCase):
    def test_an_exact_repeat_is_not_scored_again(self):
        model = Model(p=0.9)
        guard = proxy.Guard(model)
        first, second, other = judge(guard, "select 1", "select 1", "select  1")
        self.assertEqual((first[1], second[1], other[1], model.calls), ("model", "cache", "model", 2))
        self.assertEqual(first[0], second[0])

    def test_tagged_statements_are_not_cached(self):
        model = Model()
        judge(proxy.Guard(model), "/*sg session=a*/ select 1", "/*sg session=a*/ select 1")
        self.assertEqual(model.calls, 2)

    def test_size_zero_turns_it_off(self):
        model = Model()
        judge(proxy.Guard(model, cache_size=0), "select 1", "select 1")
        self.assertEqual(model.calls, 2)

    def test_failures_are_never_cached(self):
        model = Model()
        guard = proxy.Guard(model)
        model.broken = True
        with self.assertLogs("semantiguard.proxy", "ERROR"):
            self.assertEqual(judge(guard, "select 1")[0][1], "model unavailable")
        model.broken = False
        self.assertEqual(judge(guard, "select 1")[0][1], "model")

    def test_known_statements_survive_a_model_outage(self):
        model = Model()
        guard = proxy.Guard(model)
        judge(guard, "select 1")
        model.broken = True
        with self.assertLogs("semantiguard.proxy", "ERROR"):
            judge(guard, "select 2", "select 3", "select 4")  # opens the breaker
        self.assertEqual(judge(guard, "select 1")[0][:2], (False, "cache"))

    def test_strict_mode_wins_over_the_cache(self):
        class Nothing:
            def allow(self, *_):
                return False

        model = Model()
        guard = proxy.Guard(model)
        judge(guard, "select 1")
        guard.allowlist, guard.strict = Nothing(), True
        self.assertEqual(judge(guard, "select 1")[0][:2], (True, "unknown shape"))

    def test_counters(self):
        guard = proxy.Guard(Model())
        judge(guard, "select 1", "select 1")
        self.assertEqual(guard.counts, {"model": 1, "cache": 1})


class Many:
    """Scores a batch; a statement holding 'boom' breaks any batch it is in."""

    length_stats = {}

    def __init__(self):
        self.sizes = []

    def score(self, queries, endpoints, context):
        time.sleep(0.02)
        if any("boom" in q for q in queries):
            raise RuntimeError("cannot score this")
        self.sizes.append(len(queries))
        return np.array([0.9 if "attack" in q else 0.1 for q in queries])


def together(guard, texts):
    async def run():
        return await asyncio.gather(*[guard.judge(t) for t in texts])

    return asyncio.run(run())


class Batching(unittest.TestCase):
    def test_waiting_statements_are_scored_together_each_with_its_own_verdict(self):
        model = Many()
        texts = [f"select {i}" if i % 3 else f"select attack {i}" for i in range(20)]
        out = together(proxy.Guard(model, timeout=2.0), texts)
        self.assertEqual([v[0] for v in out], ["attack" in t for t in texts])
        self.assertEqual(sum(model.sizes), 20)
        self.assertLess(len(model.sizes), 5)

    def test_one_statement_that_breaks_the_model_fails_alone(self):
        with self.assertLogs("semantiguard.proxy", "ERROR"):
            out = together(proxy.Guard(Many(), timeout=2.0), ["select 1", "select boom", "select 2"])
        self.assertEqual([v[1] for v in out], ["model", "model unavailable", "model"])

    def test_long_statements_do_not_share_a_batch(self):
        model = Many()
        together(proxy.Guard(model, timeout=2.0), [f"select '{'x' * 5000}{i}'" for i in range(3)])
        self.assertEqual(model.sizes, [1, 1, 1])


class BatchFailures(unittest.TestCase):
    def test_one_slow_batch_is_one_failure_not_one_per_statement(self):
        guard = proxy.Guard(Many(), timeout=0.001)
        with self.assertLogs("semantiguard.proxy", "ERROR"):
            together(guard, [f"select {i}" for i in range(5)])
        self.assertEqual(guard.breaker.count, 1)
        self.assertTrue(guard.breaker.allows())

    def test_finding_the_statement_that_breaks_a_full_batch_takes_few_calls(self):
        model = Many()
        calls = []
        score = model.score
        model.score = lambda q, e, c: (calls.append(len(q)), score(q, e, c))[1]
        texts = [f"select {i}" for i in range(31)] + ["select boom"]
        with self.assertLogs("semantiguard.proxy", "ERROR"):
            out = together(proxy.Guard(model, timeout=5.0), texts)
        self.assertEqual([v[1] for v in out], ["model"] * 31 + ["model unavailable"])
        self.assertLessEqual(len(calls), 11)


class CpuBatches(unittest.TestCase):
    def test_a_cpu_takes_smaller_batches_so_they_finish_in_time(self):
        self.assertEqual(proxy.batching("cuda:0"), (32, 8000))
        self.assertEqual(proxy.batching("cpu"), (8, 2000))

    def test_the_guard_keeps_to_its_batch_size(self):
        model = Many()
        together(proxy.Guard(model, timeout=2.0, batch=8, batch_chars=2000), [f"select {i}" for i in range(20)])
        self.assertLessEqual(max(model.sizes), 8)


class Login(unittest.TestCase):
    def test_repeated_failures_are_throttled_before_the_password_check(self):
        from fastapi import HTTPException

        from api import main

        main.failed_logins.clear()
        request = SimpleNamespace(client=SimpleNamespace(host="203.0.113.9"))
        wrong = SimpleNamespace(username="admin", password="nope")
        codes = []
        for _ in range(7):
            with self.assertRaises(HTTPException) as caught:
                main.login_for_access_token(request, wrong)
            codes.append(caught.exception.status_code)
        self.assertEqual(codes, [401] * 5 + [429] * 2)


if __name__ == "__main__":
    unittest.main()
