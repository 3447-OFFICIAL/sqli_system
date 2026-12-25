"""Findings from the security review of 71162c0: log redaction, live-feed auth, batch cost."""
import asyncio
import os
import subprocess
import sys
import unittest

from semantiguard import events, proxy
from semantiguard.skeleton import SkeletonAllowList

SECRET = "s3cretvalue"


class Redaction(unittest.TestCase):
    def test_no_literal_survives_comments_or_broken_quoting(self):
        for sql in [f"SELECT /* ' */ name FROM u WHERE pw='{SECRET}'",
                    f"SELECT 1 -- it's\nFROM u WHERE pw='{SECRET}'",
                    f"SELECT 1 # it's\nFROM u WHERE pw='{SECRET}'",
                    f"SELECT `a'b` FROM u WHERE pw='{SECRET}'",
                    f"SELECT * FROM u WHERE pw='{SECRET}\\",
                    f"SELECT /*! '{SECRET}' */ 1",
                    f"SELECT 1 /* pw is {SECRET}",
                    f"SELECT 1 -- pw is {SECRET}",
                    f"SELECT 'a\\' , '{SECRET}'"]:  # NO_BACKSLASH_ESCAPES: ambiguous, so keep nothing
            with self.subTest(sql=sql):
                self.assertNotIn(SECRET, events.redact(sql))

    def test_a_stray_quote_in_a_code_comment_keeps_nothing(self):
        for opener in ("/*!", "/*+", "/*!99999", "/*M!"):
            for sql in [f"SELECT {opener} ' */ 1 FROM u WHERE pw='{SECRET}'",
                        f"SELECT {opener} ' */ 1 FROM u WHERE pw='{SECRET}' {opener} ' */"]:  # quotes balance
                with self.subTest(sql=sql):
                    self.assertNotIn(SECRET, events.redact(sql))

    def test_a_nested_comment_cannot_hide_a_stray_quote(self):
        for opener in ("/*!", "/*+", "/*M!"):
            for sql in [f"SELECT {opener} /* */ ' */ 1 FROM u WHERE pw='{SECRET}'",
                        f"SELECT {opener} /* */ ' */ 1 FROM u WHERE pw='{SECRET}' {opener} /* */ ' */",
                        f"SELECT {opener} /* */ ` */ 1 FROM u WHERE pw='{SECRET}' {opener} /* */ ` */"]:
                with self.subTest(sql=sql):
                    self.assertNotIn(SECRET, events.redact(sql))

    def test_a_line_comment_in_skipped_code_cannot_hide_where_a_literal_starts(self):
        for opener in ("/*!99999", "/*+", "/*M!"):
            for comment in ("#", "-- "):
                sql = f"SELECT {opener} {comment} */ '\n{SECRET}' , ''"
                with self.subTest(sql=sql):
                    self.assertNotIn(SECRET, events.redact(sql))

    def test_no_lexing_trick_around_code_comments_or_control_characters(self):
        for sql in [f"SELECT /*+ /*/ ' */ '{SECRET}' -- '",
                    f"SELECT /*! /*/ ' */ '{SECRET}' /*! /*/ ' */",
                    f"SELECT 1 --\x7f '\nFROM u WHERE pw='{SECRET}' --\x7f '"]:
            with self.subTest(sql=sql):
                self.assertNotIn(SECRET, events.redact(sql))

    def test_the_shape_of_an_attack_stays_readable(self):
        self.assertEqual(events.redact("select a from `t` where id = '' or 1=1 -- x"),
                         "select a from `t` where id = ? or ?=? -- ?")


class Socket:
    query_params: dict = {}

    def __init__(self, *messages):
        self.messages, self.closed, self.accepted = list(messages), None, False

    async def accept(self):
        self.accepted = True

    async def receive_text(self):
        if self.messages:
            return self.messages.pop(0)
        from fastapi import WebSocketDisconnect
        raise WebSocketDisconnect()

    async def close(self, code=1000):
        self.closed = code


class LiveFeed(unittest.TestCase):
    def run_socket(self, socket):
        from api import main
        joined = []
        add = main.manager.active_connections.append
        main.manager.active_connections = type("L", (list,), {"append": lambda s, c: (joined.append(c), add)})()
        try:
            asyncio.run(main.websocket_endpoint(socket))
        finally:
            main.manager.active_connections = []
        return bool(joined)

    def test_the_token_is_the_first_message_not_part_of_the_url(self):
        from api.auth import create_access_token
        self.assertTrue(self.run_socket(Socket(create_access_token({"sub": "admin"}))))

    def test_a_wrong_or_missing_token_joins_nothing(self):
        for socket in (Socket("not-a-token"), Socket()):
            self.assertFalse(self.run_socket(socket))
        url_only = Socket()
        from api.auth import create_access_token
        url_only.query_params = {"token": create_access_token({"sub": "admin"})}
        self.assertFalse(self.run_socket(url_only))


class Weighed:
    """Every statement costs four windows."""

    length_stats = {}

    def __init__(self):
        self.sizes = []

    def windows(self, query):
        return 4

    def score(self, queries, endpoints, context):
        self.sizes.append(len(queries))
        return [0.1] * len(queries)


class BatchCost(unittest.TestCase):
    def test_a_batch_stays_inside_the_window_budget(self):
        model = Weighed()

        async def run():
            guard = proxy.Guard(model, timeout=2.0, max_windows=10, cache_size=0)
            return await asyncio.gather(*[guard.judge(f"select {i}") for i in range(9)])

        self.assertEqual([v[1] for v in asyncio.run(run())], ["model"] * 9)
        self.assertLessEqual(max(model.sizes) * 4, 10)


class DefaultPassword(unittest.TestCase):
    def start(self, **env):
        clean = {k: v for k, v in os.environ.items() if not k.startswith("AEGIS_")}
        code = ("from api import auth; "
                "print(bool(auth.authenticate_user('admin', 'admin123')))")
        return subprocess.run([sys.executable, "-c", code], env={**clean, **env}, capture_output=True, text=True)

    def test_there_is_no_built_in_password(self):
        run = self.start()
        self.assertEqual(run.stdout.strip(), "False", run.stderr)
        self.assertIn("generated", run.stderr)  # the operator has to be able to read the one in use

    def test_a_configured_password_is_used_and_never_printed(self):
        run = self.start(AEGIS_ADMIN_PASSWORD="admin123")
        self.assertEqual(run.stdout.strip(), "True", run.stderr)
        self.assertNotIn("admin123", run.stderr)


class AllowList(unittest.TestCase):
    def test_a_statement_that_reads_two_ways_is_not_allowed(self):
        allow = SkeletonAllowList().fit(["SELECT * FROM u WHERE a='bob'"])
        self.assertTrue(allow.allow("SELECT * FROM u WHERE a='alice'"))
        self.assertTrue(allow.allow(r"SELECT * FROM u WHERE a='a\\b'"))  # both readings agree
        for sql in [r"SELECT * FROM u WHERE a='\' OR 1=1 -- '", "SELECT * FROM u WHERE a='\ufffd'",
                    "SELECT * FROM u WHERE a='\u5b57\\\\'"]:  # GBK can eat a backslash after a wide character
            with self.subTest(sql=sql):
                self.assertFalse(allow.allow(sql))


class Oversized(unittest.TestCase):
    def logged(self, command):
        rows = []

        class Log:
            def record(self, **row):
                rows.append(row["query"])

        async def run():
            def packet(sequence, body):
                return len(body).to_bytes(3, "little") + bytes([sequence]) + body

            async def mysql(reader, writer):
                writer.write(packet(0, b"\x0a8.0\x00" + bytes(40)))
                while await reader.read(65536):
                    pass
                writer.close()

            server = await asyncio.start_server(mysql, "127.0.0.1", 0)
            guard = proxy.Guard(None, mode="observe", log=Log())
            front = await proxy.serve(guard, ("127.0.0.1", 0), server.sockets[0].getsockname()[:2])
            reader, writer = await asyncio.open_connection(*front.sockets[0].getsockname()[:2])
            await proxy.read_packet(reader)
            writer.write(packet(1, bytes(32)))  # the handshake answer
            writer.write(packet(0, bytes([command]) + SECRET.encode() + b"x" * proxy.MAX_STATEMENT))
            await writer.drain()
            for _ in range(200):
                if rows:
                    break
                await asyncio.sleep(0.01)
            writer.close()
            front.close()
            server.close()

        asyncio.run(run())
        return rows

    def test_only_a_statement_has_its_text_logged(self):
        self.assertIn(SECRET, self.logged(0x03)[0])  # COM_QUERY
        self.assertNotIn(SECRET, self.logged(0x18)[0])  # COM_STMT_SEND_LONG_DATA


class AllowListNames(unittest.TestCase):
    def test_digits_in_a_name_are_part_of_the_shape(self):
        allow = SkeletonAllowList().fit(["SELECT balance FROM tenant_123.accounts WHERE id = 5",
                                         "SELECT a FROM `2024` WHERE b = 0x1F"])
        self.assertTrue(allow.allow("SELECT balance FROM tenant_123.accounts WHERE id = 9.5"))
        self.assertTrue(allow.allow("SELECT a FROM `2024` WHERE b = 7"))
        self.assertFalse(allow.allow("SELECT balance FROM tenant_456.accounts WHERE id = 5"))
        self.assertFalse(allow.allow("SELECT a FROM `2025` WHERE b = 0x1F"))


class Retention(unittest.TestCase):
    def test_a_running_api_drops_expired_rows_once_a_day(self):
        from api import main
        purges = []

        class Store:
            def purge(self):
                purges.append(1)

            def latest(self, limit):
                return []

            def after(self, last):
                return []

        async def run():
            task = asyncio.create_task(main.stream_decisions())
            await asyncio.sleep(1.5)  # two turns of the loop
            task.cancel()

        previous, main.store = main.store, Store()
        try:
            asyncio.run(run())
        finally:
            main.store = previous
        self.assertEqual(len(purges), 1)


if __name__ == "__main__":
    unittest.main()
