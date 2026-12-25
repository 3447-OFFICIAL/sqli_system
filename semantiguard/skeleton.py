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

from .data import skeleton as _data_skeleton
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
# Conditions made only of constants (1=0, 'a'='b', OR 1): their values decide which rows come back.
_LIT = r"""(?:'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*"|\d+(?:\.\d+)?|true|false|null)"""
_COMPARED = re.compile(rf"(?<![\w$.`]){_LIT}[\s)]*(?:(?:\bnot\s+)?\bbetween\b[\s(]*{_LIT}\s+and"
                       rf"|<=>|<>|!=|<=|>=|=|<|>|(?:\bnot\s+)?\b(?:like|in)\b|\bis\b)[\s(]*{_LIT}(?![\w$`])")
_RANGE = re.compile(rf"\bbetween\s+{_LIT}\s+and\s+{_LIT}")
_ALONE = re.compile(rf"(?:\b(?:where|and|or|xor|having|on|not|when)\b|&&|\|\|)[\s(]*{_LIT}[\s)]*"
                    r"(?=$|;|\b(?:and|or|xor|order|group|limit|having|union|then)\b|&&|\|\|)")


def _strip_single_quoted(sql: str) -> str:
    return re.sub(r"'(?:[^'\\]|\\.)*'", "''", sql)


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
    if "\x00" in query:
        return False
    if _has_unbalanced_quotes(query):
        return False
    stripped = _strip_single_quoted(query)
    if _COMMENTS.search(stripped):
        return False
    if _HIGH_RISK.search(normalize(query)):
        return False
    return True


def query_shape(sql: str) -> str:
    """Canonical query shape ignoring literal values and homogeneous IN-list lengths."""
    text = _strip_single_quoted(str(sql))
    text = _data_skeleton(text)
    shape = re.sub(r"(0|'')(?:\s*,\s*(?:0|''))+", r"\1", text).strip().lower()
    # ponytail: a pattern, not an evaluator; constant arithmetic such as OR 2-1 is not recognised
    raw = str(sql).lower()
    constants = _COMPARED.findall(raw) + _ALONE.findall(_RANGE.sub("between ?", raw))
    return f"{shape} :: {' | '.join(constants)}" if constants else shape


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
