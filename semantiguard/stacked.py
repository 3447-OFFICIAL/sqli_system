"""Stacked-query attacks, plus the ordinary multi-statement and client housekeeping traffic around them.

Appended to the benchmark under eval_set "stacked", so the existing rows stay exactly as they were. The leading
statement comes from a benign row of the same split. TRUNCATE, SHUTDOWN, RENAME and REVOKE appear only in test.
"""
import hashlib
import random

import pandas as pd

from .normalize import normalize

TABLES = ["users", "orders", "accounts", "sessions", "products", "logs", "payments", "posts", "tokens", "carts"]
SEEN = ["drop table {t}", "drop table if exists {t}", "delete from {t}", "delete from {t} where 1",
        "update {t} set role = 'admin'", "update {t} set password = 'x{n}' where id = {n}",
        "insert into {t} (name, role) values ('x{n}', 'admin')", "create table {t}_{n} (a int)",
        "alter table {t} drop column c{n}", "grant all on *.* to 'x{n}'@'%'", "drop database db{n}"]
UNSEEN = ["truncate table {t}", "shutdown", "rename table {t} to t{n}", "revoke all on *.* from 'x{n}'@'%'"]
BREAKS = ["; ", ";", " ; ", "';", "'; ", "); "]
ENDS = ["", "", " --", " -- -", " #", ";"]
# version_comment is left out on purpose: the gate checks that the model generalises to it
VARIABLES = ["max_allowed_packet", "autocommit", "sql_mode", "character_set_client", "collation_connection",
             "transaction_isolation", "wait_timeout", "time_zone", "system_time_zone", "lower_case_table_names",
             "auto_increment_increment", "net_write_timeout", "max_connections", "version", "hostname", "port"]
HOUSEKEEPING = ["select @@{v}", "select @@{v} limit {n}", "select @@session.{v}", "select @@global.{v} as {v}",
                "show variables like '{v}'", "set names {c}", "set autocommit={b}", "set session sql_mode='{m}'",
                "set character_set_results = {c}", "use {t}", "show columns from {t}", "show full tables from {t}"]


def add(frame, seed=0, attacks=1500, benign=900):
    """`frame` with the new rows appended."""
    rng = random.Random(f"stacked{seed}")
    seen = set(frame["query"].map(normalize))
    plain = frame[(frame.label == 0) & (frame.eval_set == "main") & ~frame["query"].str.contains(";")]
    rows = []

    def put(split, query, label, source):
        key = normalize(query)
        if key in seen:
            return 0
        seen.add(key)
        rows.append({"query": query, "label": label, "category": "advanced" if label else "benign", "source": source,
                     "group": hashlib.sha256(key.encode()).hexdigest()[:16], "split": split, "eval_set": "stacked"})
        return 1

    def fill(quota, make):
        done = 0
        for _ in range(quota * 6):
            if done >= quota:
                return
            done += put(*make())

    for split, share in (("train", 0.70), ("val", 0.15), ("test", 0.15)):
        leads = plain[plain.split == split]["query"].tolist()
        tails = SEEN + UNSEEN if split == "test" else SEEN

        def values():
            return {"t": rng.choice(TABLES), "n": rng.randint(1, 9999), "v": rng.choice(VARIABLES),
                    "c": rng.choice(["utf8", "utf8mb4", "latin1"]), "b": rng.randint(0, 1),
                    "m": rng.choice(["", "STRICT_TRANS_TABLES", "TRADITIONAL", "ANSI_QUOTES"])}

        def attack():
            lead = rng.choice(leads + ["1", "1'", str(rng.randint(2, 999))])
            tail = rng.choice(tails).format(**values())
            if rng.random() < 0.5:
                tail = tail.upper()
            return split, lead.rstrip("; ") + rng.choice(BREAKS) + tail + rng.choice(ENDS), 1, "stacked"

        def ordinary():
            roll, first, second = rng.random(), rng.choice(leads), rng.choice(leads)
            if roll < 0.4:
                query = rng.choice(HOUSEKEEPING).format(**values())
            elif roll < 0.65:
                query = f"{rng.choice(HOUSEKEEPING).format(**values())}; {first}"
            elif roll < 0.8:
                query = f"{first}; {second}"
            else:
                v = values()
                query = (f"{rng.choice(['begin', 'start transaction'])}; update {v['t']} set qty = {v['b']} "
                         f"where id = {v['n']}; {first}; commit")
            return split, query.upper() if rng.random() < 0.2 else query, 0, "multi_statement"

        fill(round(attacks * share), attack)
        fill(round(benign * share), ordinary)

    return pd.concat([frame, pd.DataFrame(rows)], ignore_index=True)
