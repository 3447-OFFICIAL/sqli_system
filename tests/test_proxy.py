"""Run: python -m unittest tests.test_proxy (no MySQL or model needed)."""
import asyncio
import struct
import unittest

from semantiguard import proxy


class Broken:
    length_stats = {}

    def score(self, *args):
        raise RuntimeError("model down")


class ProxyRules(unittest.TestCase):
    def test_only_a_leading_tag_is_read(self):
        self.assertEqual(proxy.read_tag("/*sg endpoint=lookup session=a*/ select 1"),
                         ({"endpoint": "lookup", "session": "a"}, "select 1"))
        injected = "select 1 where a='' /*sg endpoint=admin*/"
        self.assertEqual(proxy.read_tag(injected), ({}, injected))

    def test_greeting_loses_tls_and_keeps_the_rest(self):
        greeting = (b"\x0a8.0\x00" + b"\x01\x00\x00\x00" + b"12345678\x00" + struct.pack("<H", 0xFFFF)
                    + b"\x21\x02\x00" + struct.pack("<H", 0xFFFF) + b"tail")
        out = proxy.restrict_greeting(greeting)
        self.assertEqual(len(out), len(greeting))
        low, high = struct.unpack_from("<H", out, 18)[0], struct.unpack_from("<H", out, 23)[0]
        self.assertEqual(low, 0xFFFF & ~(proxy.SSL | proxy.COMPRESS))
        self.assertEqual(high, 0xFFFF & ~((proxy.ZSTD | proxy.QUERY_ATTRIBUTES) >> 16))

    def test_breaker_opens_then_retries_after_cooldown(self):
        now = [0.0]
        breaker = proxy.CircuitBreaker(failures=2, cooldown=10, clock=lambda: now[0])
        breaker.failure()
        self.assertTrue(breaker.allows())
        breaker.failure()
        self.assertFalse(breaker.allows())
        now[0] = 11
        self.assertTrue(breaker.allows())

    def test_failing_model_falls_back_to_rules_not_to_allow_all(self):
        guard = proxy.Guard(Broken())
        self.assertEqual(asyncio.run(guard.blocks("1' union select password from users")), (True, "rules"))
        self.assertEqual(asyncio.run(guard.blocks("select name from users where id = 5")), (False, "rules"))


if __name__ == "__main__":
    unittest.main()
