"""Build the evaluation dataset. Usage: python -m semantiguard.data [--seed 0]

Splitting is by seed: every payload (and every benign template) is assigned to train, val or test by a hash of
its skeleton *before* anything is derived from it, so no variant of a test payload is ever seen in training.
Downloaded files stay under data/ (git-ignored); sqlmap is GPLv2, so payloads are never committed.
"""
import argparse
import hashlib
import json
import os
import random
import re
import string
import urllib.request
import xml.etree.ElementTree as ET

import pandas as pd

from . import mutate, stacked
from .normalize import normalize

RAW = os.path.join("data", "raw")
SECLISTS = "https://raw.githubusercontent.com/danielmiessler/SecLists/master/Fuzzing/Databases/SQLi/"
SQLMAP = "https://raw.githubusercontent.com/sqlmapproject/sqlmap/master/data/xml/payloads/"
GRETEL = "https://huggingface.co/datasets/gretelai/synthetic_text_to_sql/resolve/main/"
FILES = {
    "seclists": (SECLISTS, ["Generic-BlindSQLi.fuzzdb.txt", "Generic-SQLi.txt", "MSSQL.fuzzdb.txt",
                            "MySQL-SQLi-Login-Bypass.fuzzdb.txt", "MySQL.fuzzdb.txt", "Oracle.fuzzdb.txt",
                            "SQLi-Polyglots.txt", "quick-SQLi.txt", "sqli.auth.bypass.txt"]),
    "sqlmap": (SQLMAP, ["boolean_blind.xml", "error_based.xml", "inline_query.xml", "stacked_queries.xml",
                        "time_blind.xml", "union_query.xml"]),
    "gretel": (GRETEL, ["synthetic_text_to_sql_train.snappy.parquet", "synthetic_text_to_sql_test.snappy.parquet"]),
}
# Caps taken from the report's SQLIntentDB mix; the stats file records what was really reached.
TARGETS = {"benign": 18000, "classic": 9000, "advanced": 9000, "obfuscated": 9000, "second_order": 4500}
FRACTIONS = {"train": 0.70, "val": 0.15, "test": 0.15}
KAGGLE_BENIGN = 6000
LLM_FILE = os.path.join("data", "llm_attacks.jsonl")

ADVANCED = re.compile(r"union|;|sleep|benchmark|waitfor|extractvalue|updatexml|information_schema|substr|"
                      r"load_file|outfile|xp_|dbms_|cast\s*\(|convert\s*\(|\(\s*select", re.IGNORECASE)

NAMES = ["O'Brien", "D'Angelo", "N'Diaye", "O'Connor", "L'Oreal", "Smith", "Garcia", "Chen", "Patel", "Okafor"]
WORDS = ["union", "select", "committee", "drop", "table", "order", "group", "where", "from", "insert", "update",
         "delete", "sleep", "or", "and", "street", "union jack", "tickets", "report", "sale", "rock", "roll",
         "coffee", "shop", "manager", "district", "annual", "review", "null", "true"]
PATTERNS = ["{n}", "{w} {w}", "{w} {w} {w}", "{n}'s {w}", "{w} & {w} -- live", "#{d} {w} {w}", "{d}={d} {w}",
            "{w}; {w} and {w}", "{n} ({w}) - 100% {w}", "the {w} of {n}", "{w}@{w}.com", "/{w}/{w}?id={d}",
            "{d}", "{w} /* {w} */", "can't {w} the {w}"]
STORE = ["INSERT INTO users (username, bio) VALUES ('{a}', '{b}')",
         "INSERT INTO comments (post_id, body) VALUES ({d}, '{a}')",
         "UPDATE profiles SET display_name = '{a}', city = '{b}' WHERE id = {d}",
         "INSERT INTO tickets (title, note, priority) VALUES ('{a}', '{b}', {d})",
         "UPDATE accounts SET security_answer = '{a}' WHERE user_id = {d}",
         "INSERT INTO audit (actor, detail) VALUES ('{b}', '{a}')"]


def fetch():
    for folder, (base, names) in FILES.items():
        os.makedirs(os.path.join(RAW, folder), exist_ok=True)
        for name in names:
            path = os.path.join(RAW, folder, name)
            if not os.path.exists(path):
                print("downloading", base + name, flush=True)
                urllib.request.urlretrieve(base + name, path + ".part")
                os.replace(path + ".part", path)


def skeleton(text):
    """Queries that differ only in numbers or cosmetic encoding share a skeleton, hence a split."""
    return re.sub(r"\d+", "0", normalize(text))


def split_of(group, seed):
    value = int(hashlib.sha256(f"{seed}:{group}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return "train" if value < 0.70 else "val" if value < 0.85 else "test"


def fill_placeholders(payload, rng):
    values = {}

    def value(m):
        name = m.group(1)
        if name not in values:
            if name.startswith("RANDNUM"):
                values[name] = str(rng.randint(1000, 9999))
            elif name.startswith("RANDSTR"):
                values[name] = "".join(rng.choices(string.ascii_letters, k=4))
            else:
                values[name] = {"SLEEPTIME": "5", "INFERENCE": "1=1", "QUERY": "select version()",
                                "DELIMITER_START": "qkvq", "DELIMITER_STOP": "qzxq", "ORIGVALUE": "1",
                                "GENERIC_SQL_COMMENT": "-- -", "SPACE_REPLACE": "_"}.get(name, "1")
        return values[name]

    return re.sub(r"\[([A-Z_0-9]+)\]", value, payload)


def attack_seeds(rng):
    """(payload, source) pairs from the downloaded lists."""
    out = []
    for name in FILES["seclists"][1]:
        with open(os.path.join(RAW, "seclists", name), encoding="utf-8", errors="ignore") as f:
            out += [(line.strip(), "seclists") for line in f if len(line.strip()) >= 4]
    for name in FILES["sqlmap"][1]:
        # stdlib parser: expat fetches no external entities and caps entity expansion; files are sqlmap's own.
        for test in ET.parse(os.path.join(RAW, "sqlmap", name)).getroot().iter("test"):
            payload = (test.findtext("request/payload") or "").strip()
            if payload:
                for prefix in ("1 ", "1' ", "1) ", "'; " if payload.startswith(";") else "\" "):
                    out.append((prefix + fill_placeholders(payload, rng), "sqlmap"))
    return out


def gretel_templates():
    """(before, after, kind) slots cut out of ordinary SQL, plus the literals that filled them."""
    frames = [pd.read_parquet(os.path.join(RAW, "gretel", name), columns=["sql"]) for name in FILES["gretel"][1]]
    templates, literals = [], []
    for sql in pd.concat(frames)["sql"]:
        sql = " ".join(str(sql).split())
        text = re.search(r"=\s*'([^']{1,40})'", sql)
        number = re.search(r"[=<>]\s*(\d+)\b(?!['.-])", sql)
        if text:
            templates.append((sql[:text.start(1) - 1], sql[text.end(1) + 1:], "text"))
            literals.append(text.group(1))
        elif number:
            templates.append((sql[:number.start(1)], sql[number.end(1):], "number"))
    return templates, literals


def embed(template, value):
    before, after, kind = template
    return before + (f"'{value}'" if kind == "text" else value) + after


def benign_value(values, split, seed, rng):
    """A literal seen in real SQL, or a made-up awkward one (apostrophes, SQL words) belonging to this split."""
    if rng.random() < 0.5:
        return rng.choice(values[split])
    while True:
        out = rng.choice(PATTERNS)
        while "{" in out:
            out = out.replace("{n}", rng.choice(NAMES), 1).replace("{w}", rng.choice(WORDS), 1)
            out = out.replace("{d}", str(rng.randint(1, 9999)), 1)
        if split_of(skeleton(out), seed) == split:
            return out


def pools(items, key, seed):
    out = {name: [] for name in FRACTIONS}
    for item in items:
        out[split_of(skeleton(key(item)), seed)].append(item)
    return out


def build(seed=0, data_path=os.path.join("data", "SQL_Dataset.csv")):
    fetch()
    rng = random.Random(seed)
    kaggle = pd.read_csv(data_path).dropna()
    kaggle = kaggle[kaggle["Label"].astype(str).isin(["0", "1"])]
    kaggle_benign = [str(q) for q in kaggle[kaggle["Label"].astype(int) == 0]["Query"]]
    kaggle_attacks = [(str(q), "kaggle") for q in kaggle[kaggle["Label"].astype(int) == 1]["Query"]]
    templates, literals = gretel_templates()

    seeds = pools(attack_seeds(rng) + kaggle_attacks, lambda s: s[0], seed)
    slots = pools(templates, lambda t: t[0] + "?" + t[1], seed)
    values = pools(sorted(set(literals)), str, seed)
    plain = pools(kaggle_benign, str, seed)

    rows, seen = [], set()

    def add(query, label, category, source, group, split, eval_set="main"):
        key = query.lower()
        if key in seen:
            return 0
        seen.add(key)
        rows.append({"query": query, "label": label, "category": category, "source": source,
                     "group": hashlib.sha256(group.encode()).hexdigest()[:16], "split": split, "eval_set": eval_set})
        return 1

    def fill(quota, make):
        done = 0
        for _ in range(quota * 6):
            if done >= quota:
                return
            item = make()
            if item:
                done += add(*item)

    def attack_row(split, category):
        payload, source = rng.choice(seeds[split])
        if (ADVANCED.search(payload) is not None) != (category == "advanced"):
            return None
        if source == "kaggle" or rng.random() < 0.5:
            query = payload
        else:
            query = embed(rng.choice(slots[split]), payload)
        return query, 1, category, source, skeleton(payload), split

    def obfuscated_row(split, families, eval_set):
        payload, source = rng.choice(seeds[split])
        text = payload if rng.random() < 0.5 else embed(rng.choice(slots[split]), payload)
        query, family = mutate.apply(text, families, rng)
        if not query:
            return None
        return query, 1, "obfuscated", f"mutation:{family}", skeleton(payload), split, eval_set

    def long_value(split):
        """Half the time, free text as long as an attack payload, so that length gives little away."""
        value = benign_value(values, split, seed, rng)
        if rng.random() < 0.5:
            target = len(rng.choice(seeds[split])[0])
            while len(value) < target:
                value += rng.choice([" ", ", ", ". ", " - "]) + benign_value(values, split, seed, rng)
        return value

    def stored_row(split, label):
        if label:
            payload, source = rng.choice(seeds[split])
            value = payload.replace("'", "''")
        else:
            payload, source = long_value(split), "generated"
            value = payload.replace("'", "''")
        other = benign_value(values, split, seed, rng).replace("'", "''")
        query = rng.choice(STORE).format(a=value, b=other, d=rng.randint(1, 9999))
        return query, label, "second_order" if label else "benign", source, skeleton(payload), split

    def benign_row(split, families):
        """Ordinary traffic in the same shapes as the attacks, so shape alone gives nothing away."""
        value = long_value(split)
        roll = rng.random()
        if roll < 0.2:
            return stored_row(split, 0)
        if roll < 0.65:
            template = rng.choice(slots[split])
            if template[2] == "number":
                value = str(rng.randint(1, 99999))
            query = embed(template, value.replace("'", "''") if template[2] == "text" else value)
            group = template[0] + "?" + template[1]
        else:
            query, group = value, value
        source = "generated"
        if rng.random() < 0.25:  # benign traffic gets encoded and reformatted too
            changed, family = mutate.apply(query, families, rng)
            if changed:
                query, source = changed, f"mutation:{family}"
        return query, 0, "benign", source, skeleton(group), split

    for split, fraction in FRACTIONS.items():
        take = rng.sample(plain[split], min(len(plain[split]), round(KAGGLE_BENIGN * fraction)))
        for query in take:
            add(query, 0, "benign", "kaggle", skeleton(query), split)
        fill(round(TARGETS["benign"] * fraction) - len(take), lambda: benign_row(split, mutate.SEEN))
        for category in ("classic", "advanced"):
            fill(round(TARGETS[category] * fraction), lambda: attack_row(split, category))
        fill(round(TARGETS["obfuscated"] * fraction), lambda: obfuscated_row(split, mutate.SEEN, "main"))
        fill(round(TARGETS["second_order"] * fraction), lambda: stored_row(split, 1))

    fill(900, lambda: obfuscated_row("test", mutate.HELD_OUT, "heldout_mutation"))
    fill(300, lambda: benign_row("test", mutate.HELD_OUT)[:6] + ("heldout_mutation",))

    if os.path.exists(LLM_FILE):  # written by semantiguard.llm; test only, never trained on
        with open(LLM_FILE, encoding="utf-8") as f:
            for line in f:
                item = json.loads(line)
                add(item["query"], 1, "ai_generated", f"llm:{item['model']}", skeleton(item["query"]), "test",
                    "zero_day")

    return stacked.add(drop_leaks(pd.DataFrame(rows)), seed)


def drop_leaks(df):
    """Remove text that is identical after normalisation across splits (or carries both labels)."""
    key = df["query"].map(normalize)
    keep = key.map(df.groupby(key)["label"].nunique()) == 1
    train = set(key[(df["split"] == "train") & keep])
    val = set(key[(df["split"] == "val") & keep])
    keep &= ~((df["split"] == "val") & key.isin(train))
    keep &= ~((df["split"] == "test") & key.isin(train | val))
    return df[keep].reset_index(drop=True)


def stats(df):
    from sklearn.linear_model import LogisticRegression

    key = df["query"].map(normalize)
    for column in (key, df["group"]):
        parts = [set(column[(df["split"] == s) & (df["eval_set"] == "main")]) for s in FRACTIONS]
        assert not (parts[0] & parts[1] or parts[0] & parts[2] or parts[1] & parts[2]), "leak between splits"
    assert not set(key[df["split"] == "train"]) & set(key[df["split"] == "test"]), "leak into test"

    shape = pd.DataFrame({"length": df["query"].str.len(),
                          "select": df["query"].str.lower().str.startswith("select").astype(int)})
    train, test = df["split"] == "train", (df["split"] == "test") & (df["eval_set"] == "main")
    shortcut = LogisticRegression(max_iter=1000).fit(shape[train], df["label"][train])
    return {
        "rows": len(df),
        "by_split_and_category": df.groupby(["split", "eval_set", "category"]).size().rename("n").reset_index()
        .to_dict("records"),
        "by_source": df["source"].value_counts().to_dict(),
        "unique_groups_by_category": df.groupby("category")["group"].nunique().to_dict(),
        "median_length_by_label": shape["length"].groupby(df["label"]).median().to_dict(),
        "starts_with_select_by_label": shape["select"].groupby(df["label"]).mean().to_dict(),
        "shortcut_accuracy_length_and_select": float(shortcut.score(shape[test], df["label"][test])),
        "majority_class_accuracy": float(max(df["label"][test].mean(), 1 - df["label"][test].mean())),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    frame = build(args.seed)
    frame.to_csv(os.path.join("data", f"dataset_seed{args.seed}.csv"), index=False)
    report = stats(frame)
    os.makedirs("results", exist_ok=True)
    with open(os.path.join("results", f"dataset_stats_seed{args.seed}.json"), "w") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))
