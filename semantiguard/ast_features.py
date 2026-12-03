"""The paper's 19 structural features: 11 clause flags + 8 scalars.

The paper lists "a 12-clause vector" plus these 8 and calls the total 19; 11 flags is what adds up.
Only sqlparse's lexer is used: injected input is usually not a valid statement, and the lexer never rejects it.
"""
import re

from sqlparse import lexer
from sqlparse import tokens as T
from urllib.parse import unquote

from .normalize import normalize

CLAUSES = ("select", "insert", "update", "delete", "from", "where", "join", "union", "group by", "order by", "having")
NAMES = tuple(f"has_{c.replace(' ', '_')}" for c in CLAUSES) + (
    "subquery_depth", "union_count", "predicate_complexity", "distinct_tables", "function_density",
    "has_wildcard", "has_schema_token", "comment_ratio")
SCHEMA = re.compile(r"information_schema|sysobjects|syscolumns|sys\.\w+|pg_catalog|pg_user|sqlite_master|"
                    r"mysql\.\w+|all_tables|all_users|@@\w+|rdb\$\w+|msysaccessobjects")
COMPARISON = {"=", "<", ">", "<=", ">=", "<>", "!=", "like", "rlike", "regexp", "in", "between"}


def features(query: str) -> list[float]:
    text = normalize(query)
    tokens = [(kind, " ".join(value.split())) for kind, value in lexer.tokenize(text)
              if kind not in T.Whitespace and value.strip()]
    values = [value for _, value in tokens]
    keywords = [value for kind, value in tokens if kind in T.Keyword]

    flags = [float(any(re.search(rf"\b{clause}\b", k) for k in keywords)) for clause in CLAUSES]

    stack, depth = [], 0
    for i, value in enumerate(values):
        if value == "(":
            stack.append(i + 1 < len(values) and values[i + 1] == "select")
            depth = max(depth, sum(stack))
        elif value == ")" and stack:
            stack.pop()

    tables = {values[i + 1] for i, value in enumerate(values[:-1])
              if re.fullmatch(r"from|into|update|(\w+ )*join", value) and re.match(r"[a-z_\[`]", values[i + 1])}
    functions = sum(1 for i, value in enumerate(values[1:], 1) if value == "(" and re.fullmatch(r"\w+", values[i - 1]))
    comments = len(re.findall(r"--|#|/\*", unquote(unquote(str(query)))))
    count = max(len(values), 1)

    return flags + [
        float(depth),
        float(sum(k.startswith("union") for k in keywords)),
        float(sum(v in ("and", "or", "xor", "||", "&&") or v in COMPARISON for v in values)),
        float(len(tables)),
        functions / count,
        float(any(kind in T.Wildcard for kind, _ in tokens)),
        float(SCHEMA.search(text) is not None),
        comments / count,
    ]
