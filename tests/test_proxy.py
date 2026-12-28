"""Run: python -m unittest tests.test_proxy (no MySQL or model needed)."""
import asyncio
import contextlib
import io
import struct
import time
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
        self.assertEqual(high, 0xFFFF & ~((proxy.ZSTD | proxy.QUERY_ATTRIBUTES | proxy.MULTI_STATEMENTS) >> 16))

    def test_breaker_opens_then_retries_after_cooldown(self):
        now = [0.0]
        breaker = proxy.CircuitBreaker(failures=2, cooldown=10, clock=lambda: now[0])
        breaker.failure()
        self.assertTrue(breaker.allows())
        breaker.failure()
        self.assertFalse(breaker.allows())
        now[0] = 11
        self.assertTrue(breaker.allows())

    def test_client_cannot_switch_on_what_the_proxy_cannot_read(self):
        plain = struct.pack("<I", 0x0200 | 0x8000) + bytes(28)
        self.assertTrue(proxy.client_acceptable(plain))
        for flag in (proxy.SSL, proxy.COMPRESS, proxy.ZSTD):
            self.assertFalse(proxy.client_acceptable(struct.pack("<I", 0x0200 | flag) + bytes(28)))

    def test_query_attribute_claim_is_withdrawn_before_the_server_sees_it(self):
        packet = struct.pack("<I", 0x0200 | proxy.QUERY_ATTRIBUTES) + b"rest"
        self.assertEqual(proxy.restrict_client(packet), struct.pack("<I", 0x0200) + b"rest")

    def test_failing_model_refuses_by_default(self):
        guard = proxy.Guard(Broken())
        self.assertEqual(asyncio.run(guard.blocks("select 1")), (True, "model unavailable"))
        self.assertEqual(asyncio.run(guard.blocks("x" * 70000)), (True, "size limit"))

    def test_rules_fallback_is_opt_in(self):
        guard = proxy.Guard(Broken(), on_failure="rules")
        self.assertEqual(asyncio.run(guard.blocks("1' union select password from users")), (True, "rules"))
        self.assertEqual(asyncio.run(guard.blocks("select name from users where id = 5")), (False, "rules"))


    def test_the_command_line_starts_in_observe_mode(self):
        self.assertEqual(proxy.build_parser().parse_args([]).mode, "observe")

    def test_session_statements_pass_without_the_model(self):
        guard = proxy.Guard(Broken())  # the model would refuse everything
        for text in ("BEGIN", "commit;", "ROLLBACK", "START TRANSACTION", "SET NAMES utf8mb4",
                     "set names 'utf8mb4' collate utf8mb4_general_ci", "select @@version_comment limit 1",
                     "SELECT @@version"):
            with self.subTest(text):
                self.assertEqual(asyncio.run(guard.blocks(text)), (False, "session statement"))

    def test_nothing_can_ride_along_with_a_session_statement(self):
        guard = proxy.Guard(Broken())
        for text in ("BEGIN; DROP TABLE users", "SET NAMES utf8mb4, @x = load_file('/etc/passwd')",
                     "select @@version, password from users", "commit -- x\nunion select 1"):
            with self.subTest(text):
                self.assertTrue(asyncio.run(guard.blocks(text))[0])

    def test_strict_mode_still_refuses_an_unlearned_session_statement(self):
        class Nothing:
            def allow(self, *args):
                return False

        guard = proxy.Guard(Broken(), allowlist=Nothing(), strict=True)
        self.assertEqual(asyncio.run(guard.blocks("BEGIN")), (True, "unknown shape"))

    def test_a_charset_the_proxy_cannot_read_is_not_waved_through(self):
        guard = proxy.Guard(Broken())
        for charset in ("gbk", "big5", "sjis", "cp932"):
            with self.subTest(charset):
                self.assertTrue(asyncio.run(guard.blocks(f"SET NAMES {charset}"))[0])

    def test_long_whitespace_is_rejected_quickly(self):
        start = time.perf_counter()
        for text in ("begin" + " " * 60000 + "x", "select @@version" + " " * 60000 + "x"):
            self.assertIsNone(proxy.session_statement(text))
            self.assertIsNone(proxy.SESSION_STATEMENT.fullmatch(text))
        self.assertLess(time.perf_counter() - start, 0.5)

    def test_strict_needs_block_mode_to_mean_anything(self):
        parser = proxy.build_parser()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            proxy.check(parser, parser.parse_args(["--strict", "--allowlist", "a.json"]))
        proxy.check(parser, parser.parse_args(["--strict", "--allowlist", "a.json", "--mode", "block"]))

    def test_reading_or_writing_server_files_is_refused_without_the_model(self):
        guard = proxy.Guard(Broken())
        for text in ("SELECT LOAD_FILE('/etc/passwd')", "select load_file /* x */ ('/etc/passwd')",
                     "select /*!50000 load_file*/('/etc/passwd')", "select `load_file`(0x2f657463)",
                     "select * from users into outfile '/tmp/u'", "select 1 INTO/**/DUMPFILE 'x'"):
            with self.subTest(text):
                self.assertEqual(asyncio.run(guard.blocks(text)), (True, "file access"))

    def test_no_quoting_or_comment_trick_hides_them(self):
        for text in ("select '/*!', load_file('/etc/passwd'), '*/'", "select /*!99999 ' */ load_file('x') -- '",
                     "select 1.5e1into outfile 'x'", "select 1 into/*a*/outfile 'x'", "select 'a\\' , load_file(1) -- '",
                     "select /*!50000load_file*/('x')", "select load_file # y\n ('x')"):
            with self.subTest(text):
                self.assertTrue(proxy.touches_server_files(text))

    def test_longer_names_are_left_to_the_model_and_the_check_stays_quick(self):
        for text in ("insert into outfiles values (1)", "select my_load_file, load_files from uploads"):
            with self.subTest(text):
                self.assertFalse(proxy.touches_server_files(text))
        start = time.perf_counter()
        for text in ("/*!" * 20000, "load_fil" * 8000, "/*!" + "1" * 60000):
            proxy.touches_server_files(text)
        self.assertLess(time.perf_counter() - start, 0.5)

    def test_what_common_drivers_send_on_connect_passes(self):
        guard = proxy.Guard(Broken())
        for text in ("SET NAMES 'utf8mb4' COLLATE 'utf8mb4_0900_ai_ci'", "SET @@session.autocommit = OFF",
                     "SET @@session.autocommit = ON", "SELECT @@sql_mode", "SELECT @@lower_case_table_names",
                     "SELECT @@transaction_isolation"):
            with self.subTest(text):
                self.assertEqual(asyncio.run(guard.blocks(text)), (False, "session statement"))
        for text in ("SET @@global.autocommit = OFF", "SELECT @@secure_file_priv", "SELECT @@sql_mode, user()",
                     "SET @@session.autocommit = (select 1)"):
            with self.subTest(text):
                self.assertTrue(asyncio.run(guard.blocks(text))[0])


if __name__ == "__main__":
    unittest.main()
