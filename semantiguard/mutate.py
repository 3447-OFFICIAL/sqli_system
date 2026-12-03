"""The paper's 12 obfuscation families. Each takes (text, rng) and returns the rewritten text."""
import re
from urllib.parse import quote

KEYWORDS = r"\b(select|union|insert|update|delete|from|where|and|or|order|group|drop|sleep|having)\b"
LITERAL = r"'([A-Za-z0-9_ ]{1,30})'"


def _keywords(text, wrap):
    return re.sub(KEYWORDS, lambda m: wrap(m.group(0)), text, flags=re.IGNORECASE)


def url(text, rng):
    return quote(text, safe="")


def double_url(text, rng):
    return quote(quote(text, safe=""), safe="")


def unicode_fullwidth(text, rng):
    return "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" and rng.random() < 0.4 else c for c in text)


def inline_comment(text, rng):
    return text.replace(" ", "/**/")


def case_alternation(text, rng):
    return "".join(c.upper() if rng.random() < 0.5 else c.lower() for c in text)


def whitespace(text, rng):
    return re.sub(" ", lambda m: rng.choice(["\t", "\n", "\r\n", "  \t"]), text)


def hex_literal(text, rng):
    return re.sub(LITERAL, lambda m: "0x" + m.group(1).encode().hex(), text)


def concat(text, rng):
    def split(m):
        word = m.group(1)
        cut = len(word) // 2
        return f"concat('{word[:cut]}','{word[cut:]}')" if cut else m.group(0)

    return re.sub(LITERAL, split, text)


def null_byte(text, rng):
    cut = rng.randrange(len(text) + 1)
    return text[:cut] + "%00" + text[cut:]


def mysql_comment(text, rng):
    return _keywords(text, lambda word: f"/*!50000{word}*/")


def pg_dollar(text, rng):
    return re.sub(LITERAL, r"$$\1$$", text)


def mssql_bracket(text, rng):
    return re.sub(r"(?i)\b(from|into|update|table|select)\s+([a-z_][\w.]*)", r"\1 [\2]", text)


FAMILIES = {f.__name__: f for f in (url, double_url, unicode_fullwidth, inline_comment, case_alternation, whitespace,
                                    hex_literal, concat, null_byte, mysql_comment, pg_dollar, mssql_bracket)}
# Never shown in training: scored separately to see how well the system copes with a new trick.
HELD_OUT = ("unicode_fullwidth", "pg_dollar", "mssql_bracket")
SEEN = tuple(name for name in FAMILIES if name not in HELD_OUT)


def apply(text, names, rng):
    """First family in a random order of `names` that changes the text, as (text, family) or (None, None)."""
    for name in rng.sample(list(names), len(names)):
        out = FAMILIES[name](text, rng)
        if out != text:
            return out, name
    return None, None
