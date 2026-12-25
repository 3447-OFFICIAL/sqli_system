"""AMNESIA-style query-skeleton allow-list for reducing false positives on real application traffic.

A real application executes a bounded set of structural SQL query shapes repeatedly. Checking a query's
canonicalized shape against an allow-list learned from verified benign traffic lets known-safe shapes
pass without forcing the ML model to down-weight real-app SQL styles during retraining.

Safety guard: shapes containing high-risk structural signatures (UNION SELECT, stacked statements,
time-delay primitives, schema enumeration, executable comments) are never added to or accepted by the
allow-list, and raw queries with unbalanced quotes or unstripped inline/line comments are rejected.
"""
import json
import re
from typing import Dict, Iterable, Optional, Set

from .normalize import normalize

_HIGH_RISK = re.compile(
    r"\bunion\s+(?:all\s+)?select\b"
    r"|;\s*(?:select|insert|update|delete|drop|alter|create|exec|execute|declare|shutdown|waitfor)\b"
    r"|\b(?:sleep|pg_sleep|benchmark|randomblob)\s*\("
    r"|\bwaitfor\s+delay\b"
    r"|\b(?:information_schema|sysobjects|syscolumns|sqlite_master|pg_catalog)\b"
    r"|\b(?:extractvalue|updatexml|xp_cmdshell|load_file)\s*\("
    r"|\binto\s+(?:out|dump)file\b",
    re.I,
)
_COMMENTS = re.compile(r"/\*|--|#")
# One pass over the raw text. A string takes everything up to its end, or to the end of the text, so no
# input makes this backtrack.
_TOKEN = re.compile(r"""'(?:[^'\\]++|\\.|'')*+'?|"(?:[^"\\]++|\\.|"")*+"?|`[^`]*+`?|[\w$]++(?:\.\d++)?|&&|\|\|"""
                    r"""|<=>|<>|!=|<=|>=|[^\s\w$]""")
_NUMERIC = re.compile(r"(?:0x[0-9a-f]+|\d+(?:\.\d+)?)$")
_COMPARISONS = {"=", "<>", "!=", "<", ">", "<=", ">=", "<=>", "like"}
# words that cannot be the column a value is compared with
_KEYWORDS = {"and", "or", "xor", "not", "where", "having", "on", "when", "select", "then", "else", "in", "like", "is",
             "between", "values", "limit", "offset", "by", "if", "case", "end", "from", "null", "true", "false", "div",
             "mod", "binary", "regexp", "rlike"}


def _strip_single_quoted(sql: str) -> str:
    # the closing quote is optional so that an unclosed string is walked once, not once from every quote in it
    return re.sub(r"'(?:[^'\\]|\\.)*(')?", lambda m: "''" if m[1] else m[0], sql)


def _has_unbalanced_quotes(sql: str) -> bool:
    """True when single quotes remain unbalanced outside backslash escapes."""
    in_quote = False
    escaped = False
    for ch in sql:
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == "'":
            in_quote = not in_quote
    return in_quote


def is_safe_for_allowlist(query: str) -> bool:
    """Conservative structural safety gate before allowing a query to match/enter the allow-list."""
    if not query or not isinstance(query, str):
        return False
    if "\x00" in query or "\ufffd" in query:  # U+FFFD: bytes the proxy could not decode
        return False
    # NO_BACKSLASH_ESCAPES ends a string at a different quote, and charsets such as GBK can swallow a backslash
    # that follows a wide character. Refuse a backslash whenever either could move where a string ends.
    if "\\" in query and (not query.isascii() or _strip_single_quoted(query) != re.sub(r"'[^']*'", "''", query)):
        return False
    if _has_unbalanced_quotes(query):
        return False
    stripped = _strip_single_quoted(query)
    if _COMMENTS.search(stripped):
        return False
    if _HIGH_RISK.search(normalize(query)):
        return False
    return True


def _kind(token: str):
    """The placeholder for a value, or None. Kinds differ because MySQL compares col = 'x' and col = 0 very
    differently. Double-quoted text is not a value here: under ANSI_QUOTES it names a column."""
    if token[0] == "'":
        return "?s"
    if _NUMERIC.match(token):
        return "?x" if token.startswith("0x") else "?n"
    return None


def _is_column(token: str) -> bool:
    return token.startswith("`") or (bool(re.match(r"[\w$]+$", token)) and token not in _KEYWORDS
                                     and not _NUMERIC.match(token))


def query_shape(sql: str) -> str:
    """The query with "?" for the values an application varies, and everything else exactly as written.

    A value becomes "?" only where it is plainly data: compared with a column, in a column's IN list or BETWEEN
    range, in VALUES, or after LIMIT / OFFSET. Anywhere else (1=0, OR 1, IF(1=0, ..), 2-1) it keeps its value,
    because there it can decide what the statement does.
    """
    tokens = _TOKEN.findall(str(sql).lower())
    out, lists, closed_values = [], [], False  # lists: for each open "(", whether it holds a column's values

    def column_before(i):  # the token ahead of position i, skipping one "not"
        if i > 0 and tokens[i - 1] == "not":
            i -= 1
        return i > 0 and _is_column(tokens[i - 1])

    for i, token in enumerate(tokens):
        before = tokens[i - 1] if i else ""
        if token == "(":
            lists.append((before == "in" and column_before(i - 1)) or before == "values"
                         or (before == "," and closed_values))
        elif token == ")":
            closed_values = lists.pop() if lists else False
        kind = _kind(token)
        if not kind:
            out.append(token)
            continue
        sign = 1 if before == "-" and kind == "?n" else 0  # a negative number is one value
        at = i - sign
        prev = tokens[at - 1] if at else ""
        low = at - 2  # where a BETWEEN lower bound sits, ahead of "and"
        if low > 0 and tokens[low - 1] == "-":
            low -= 1
        data = ((prev in _COMPARISONS and column_before(at - 1))
                or (lists and lists[-1] and prev in ("(", ","))
                or (prev == "between" and column_before(at - 1))
                or (prev == "and" and low > 0 and tokens[low - 1] == "between" and column_before(low - 1))
                or prev in ("limit", "offset")
                or (prev == "," and at > 2 and tokens[at - 3] == "limit"))
        if data and sign:
            out.pop()
        out.append(kind if data else token)
    return re.sub(r"(\?[snx])(?: , \1)+", r"\1", " ".join(out))


class SkeletonAllowList:
    """Per-endpoint structural query-shape allow-list."""

    def __init__(self, shapes_by_endpoint: Optional[Dict[str, Set[str]]] = None):
        self.by_endpoint: Dict[str, Set[str]] = {
            ep: set(shapes) for ep, shapes in (shapes_by_endpoint or {}).items()
        }

    def add(self, query: str, endpoint: str = "unknown") -> bool:
        """Add a query's shape if it passes structural safety checks. Returns True if added."""
        if not is_safe_for_allowlist(query):
            return False
        shape = query_shape(query)
        if not shape:
            return False
        self.by_endpoint.setdefault(endpoint, set()).add(shape)
        return True

    def fit(self, queries: Iterable[str], endpoints: Optional[Iterable[str]] = None) -> "SkeletonAllowList":
        if endpoints is None:
            for q in queries:
                self.add(q, "unknown")
        else:
            for q, ep in zip(queries, endpoints):
                self.add(q, ep)
        return self

    def allow(self, query: str, endpoint: str = "unknown") -> bool:
        """Return True iff `query` is structurally safe and matches a learned shape."""
        if not is_safe_for_allowlist(query):
            return False
        shape = query_shape(query)
        if shape in self.by_endpoint.get(endpoint, ()):
            return True
        return endpoint != "unknown" and shape in self.by_endpoint.get("unknown", ())

    def __len__(self) -> int:
        return sum(len(s) for s in self.by_endpoint.values())

    def save(self, path: str) -> None:
        payload = {ep: sorted(shapes) for ep, shapes in sorted(self.by_endpoint.items())}
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)

    @classmethod
    def load(cls, path: str) -> "SkeletonAllowList":
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
        return cls({ep: set(shapes) for ep, shapes in payload.items()})
