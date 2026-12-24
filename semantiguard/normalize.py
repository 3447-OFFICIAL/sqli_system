"""Query normalisation from the paper: decode encodings, strip cosmetic obfuscation, canonicalise.

The model must never see less than the database runs. So comment CONTENTS are removed only from a real comment of a
real statement: found by lexing the raw text (before any decoding), with every quote closed. Payload fragments, text
with an unclosed quote, and anything that only looks like a comment after decoding lose just the /* */ markers.

ponytail: assumes MySQL's default backslash escapes (not NO_BACKSLASH_ESCAPES).
"""
import re
import unicodedata
from urllib.parse import unquote

STATEMENT = re.compile(r"[\s(]*(select|insert|update|delete|replace|with|create|alter|drop|truncate|set|show|begin|"
                       r"commit|rollback|call|exec|execute|grant|revoke|explain|use|lock|unlock)\b", re.IGNORECASE)
TOKEN = re.compile(r"""(?P<quote>['"`])|(?P<line>\#|--(?=[\x00-\x20\x7f]|$))|(?P<block>/\*)""")
QUOTED = {q: re.compile(rf"{q}(?:\\.|{q}{q}|[^{q}\\])*{q}", re.DOTALL) for q in "'\""}
QUOTED["`"] = re.compile(r"`(?:``|[^`])*`")
EXECUTABLE = re.compile(r"M?!|\+")
MARKERS = re.compile(r"/\*(?:M?!\d*|\+)?|\*/")


def strip_comments(text: str) -> str:
    """`text` without the contents of its real comments, or unchanged if that cannot be decided safely."""
    out, done, position = [], 0, 0
    while match := TOKEN.search(text, position):
        start = match.start()
        if match["quote"]:
            quoted = QUOTED[match["quote"]].match(text, start)
            if not quoted:
                return text  # unclosed quote: a fragment, not a statement
            position = quoted.end()
        elif match["line"]:
            end = text.find("\n", start)
            position = len(text) if end < 0 else end
        else:
            end = text.find("*/", start + 2)
            if end < 0:
                position = start + 2
                continue
            if EXECUTABLE.match(text, start + 2):
                return text  # MySQL lexes this body as code, so where it ends is not knowable here
            out += [text[done:start], " "]
            done = position = end + 2
    result = "".join(out) + text[done:]
    return result if STATEMENT.match(result) else text


def normalize(query: str) -> str:
    text = strip_comments(str(query))
    for _ in range(3):  # double / triple URL encoding
        decoded = unquote(text)
        if decoded == text:
            break
        text = decoded
    text = unicodedata.normalize("NFKC", text).replace("\x00", "")
    text = MARKERS.sub(" ", text)  # markers only: nothing found after decoding may hide text
    return re.sub(r"\s+", " ", text).strip().lower()
