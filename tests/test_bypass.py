"""Regressions for the audit findings. Run: python -m unittest tests.test_bypass (no MySQL or model needed)."""
import asyncio
import struct
import threading
import unittest

from semantiguard import proxy
from semantiguard.normalize import normalize


class CommentHiding(unittest.TestCase):
    def assertSeen(self, query, fragment="sleep(5)"):
        self.assertIn(fragment, normalize(query))

    def test_markers_inside_literals_hide_nothing(self):
        self.assertSeen("select t from p where b like '%/*%' or sleep(5) or '*/%'")
        self.assertSeen('select t from p where b = "/*" or sleep(5) or "*/"')
        self.assertSeen("select t from p where `/*` = 1 or sleep(5) or `*/` = 1")

    def test_decoding_cannot_create_a_quote_that_hides_code(self):
        self.assertSeen("select t from p where b like '%%27/*%' or sleep(5) or '*/%'")
        self.assertSeen("select t from p where b like '\uff07/*' or sleep(5) or '*/'")

    def test_markers_inside_line_comments_hide_nothing(self):
        self.assertSeen("select 1 # /*\n or sleep(5) # */")
        self.assertSeen("select 1 -- /*\n or sleep(5) -- */")

    def test_an_executable_comment_cannot_put_the_lexer_out_of_step(self):
        # MySQL runs the body of /*! */ as code, so the */ inside its string does not end it
        self.assertSeen("select * from posts where id = 0 /*!or 'a*/' = '/*' or sleep(5) or '*/' */ # '")

    def test_dash_comments_end_where_mysql_says(self):
        self.assertSeen("select 1 --\x01 /*\n or sleep(5) --\x01 */")

    def test_payload_fragments_never_lose_text(self):
        self.assertSeen("' '/*' or sleep(5) or '*/")
        self.assertEqual(normalize("1'/**/union/**/select 1"), "1' union select 1")

    def test_real_comments_in_statements_are_still_removed(self):
        self.assertEqual(normalize("select/**/1 /* note */ from t"), "select 1 from t")
        self.assertEqual(normalize("/* app */ select 1"), "select 1")
        self.assertEqual(normalize("select 1 /*!50000 union select 2*/"), "select 1 union select 2")
        self.assertEqual(normalize("SELECT%2F%2A%2A%2F1"), "select 1")


MULTI = 1 << 16


class MultiStatements(unittest.TestCase):
    def test_capability_is_withdrawn_from_client_and_server(self):
        packet = struct.pack("<I", 0x0200 | MULTI) + b"rest"
        self.assertEqual(proxy.restrict_client(packet), struct.pack("<I", 0x0200) + b"rest")
        greeting = (b"\x0a8.0\x00" + b"\x01\x00\x00\x00" + b"12345678\x00" + struct.pack("<H", 0xFFFF)
                    + b"\x21\x02\x00" + struct.pack("<H", 0xFFFF) + b"tail")
        self.assertFalse(struct.unpack_from("<H", proxy.restrict_greeting(greeting), 23)[0] & 1)


class Model:
    """Stands in for the detector; `gate` holds the worker to simulate a slow statement."""
    length_stats = {}

    def __init__(self):
        self.gate = threading.Event()
        self.gate.set()

    def windows(self, query):
        return len(query) // 100 + 1

    def score(self, queries, endpoints, context):
        self.gate.wait(5)
        return [0.0]


class Overload(unittest.TestCase):
    def test_a_costly_statement_is_refused_and_does_not_open_the_breaker(self):
        async def run():
            guard = proxy.Guard(Model(), on_failure="rules", max_windows=4)
            for _ in range(5):
                self.assertEqual(await guard.blocks("select " + "1," * 1000 + "1"), (True, "too large"))
            self.assertEqual(await guard.blocks("select 1"), (False, "model"))

        asyncio.run(run())

    def test_waiting_behind_a_slow_statement_is_busy_not_a_model_failure(self):
        async def run():
            model = Model()
            model.gate.clear()
            guard = proxy.Guard(model, on_failure="rules", timeout=0.05, queue_timeout=0.05)
            first = await guard.blocks("select 1")  # times out: the model's failure, falls back
            self.assertEqual(first, (False, "rules"))
            for _ in range(5):  # the worker is still busy: refused, never sent to the weaker check
                self.assertEqual(await guard.blocks("select 2"), (True, "busy"))
            self.assertTrue(guard.breaker.allows())
            model.gate.set()
            await asyncio.sleep(0.05)
            self.assertEqual(await guard.blocks("select 3"), (False, "model"))

        asyncio.run(run())

    def test_a_cpu_gets_a_smaller_cap_and_more_time(self):
        self.assertEqual(proxy.limits("cuda"), (300, 0.5))
        self.assertEqual(proxy.limits("cpu"), (64, 2.0))  # 62 windows measured at 1.2 s on the CPU
        self.assertEqual(proxy.limits("cpu", max_windows=10, timeout=9.0), (10, 9.0))


if __name__ == "__main__":
    unittest.main()
