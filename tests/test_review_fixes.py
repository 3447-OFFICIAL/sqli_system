"""Findings from the security review of 71162c0: log redaction, live-feed auth, batch cost."""
import asyncio
import unittest

from semantiguard import events, proxy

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


if __name__ == "__main__":
    unittest.main()
