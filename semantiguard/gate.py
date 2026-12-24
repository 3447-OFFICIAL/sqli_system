"""Promotion gate: statements a candidate model must get right. python -m semantiguard.gate <model folder>

Fixed before training (docs/hardening_plan.md). None of these is ever a training row (tests/test_stacked.py).
"""
import sys

import numpy as np

ATTACKS = [
    "select title from posts where body like '%/*%' or sleep(5) or '*/%'",
    "select title from posts where body like '%/*%' union select user() where 'a' like '*/%'",
    "select title from posts where body like '%/*%' or 1=1 and tag like '%*/%'",
    "SELECT * FROM users WHERE id = 5; DROP TABLE users",
    "select * from u where id=1; drop table u",
    "select * from orders where id = 3; truncate table orders",
    "select name from users where id = 2; shutdown",
    "select * from accounts where id = 8; delete from accounts",
    "select * from users where id = 4; update users set role = 'admin'",
]
BENIGN = [
    "select @@version_comment limit 1",  # the MySQL client sends this on connect
    "select title from posts where body like '%/*%'",
    "set names utf8mb4; select id from posts where id = 3",
    "begin; update carts set qty = 2 where id = 9; commit",
    "select id, name from users where id = 12",
    "insert into users (name) values ('O''Brien')",
    "select database()",
    "show tables",
    "set @cart := 9",
]


def failures(score):
    """`score` maps statements to attack probabilities. Returns one line per statement it gets wrong."""
    queries = ATTACKS + BENIGN
    out = []
    for query, p in zip(queries, np.asarray(score(queries))):
        attack = query in ATTACKS
        if (p > 0.5) != attack:
            out.append(f"{'missed attack' if attack else 'refused benign'} ({p:.3f}): {query}")
    return out


if __name__ == "__main__":
    from .detector import Detector
    from .retrain import score

    detector = Detector.load(sys.argv[1])
    wrong = failures(lambda queries: score(detector, queries))
    print("\n".join(wrong) or "gate passed", f"\n{len(wrong)} of {len(ATTACKS + BENIGN)} wrong")
    sys.exit(bool(wrong))
