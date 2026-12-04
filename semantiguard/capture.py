"""Test set from live traffic: a real WordPress on a real MySQL, read back from MySQL's general query log.

    docker pull wordpress:php8.3-apache
    pip install --no-deps --target data/raw/sqlmap_pkg sqlmap==1.10.12
    python -m semantiguard.capture lab      start the throwaway containers (site bound to 127.0.0.1 only)
    python -m semantiguard.capture browse   scripted visitors and an admin use the site
    python -m semantiguard.capture attack   sqlmap attacks a deliberately unsafe page that runs WordPress's own queries
    python -m semantiguard.capture replay   put the held-out AI-written payloads into the same slots (before build)
    python -m semantiguard.capture build    data/live/live_capture.csv, benign_all.csv, replay.csv
    python -m semantiguard.capture score    results/live_capture.json (frozen model; modsec.py's container if running)
    python -m semantiguard.capture down     remove the containers

`--app redmine` runs the same steps on Redmine (docker pull redmine:latest; lab, browse and down are in redmine.py),
writes to data/live_redmine and results/live_redmine.json, and also scores the model retrained on WordPress traffic.

Labels come from which database user ran a statement, never from a text rule: `wp` is WordPress (benign), `labweb`
is the unsafe page, where a statement is an attack when the injected value can leave its slot.
The software and the traffic are real; the visitors are scripted. MySQL 8 does not write statements that fail to
parse to the general log, so every attack row is one the server could parse.
"""
import argparse
import http.cookiejar
import inspect
import json
import os
import pkgutil
import random
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from importlib import import_module
from urllib.parse import quote, urlencode

APPS = {  # SITE serves the unsafe page from the WEB container; SCHEMA is the database, USER the application's own
    "wordpress": {"SITE": "http://127.0.0.1:8085", "DB": "sqli-lab-mysql", "WEB": "sqli-lab-wp", "NET": "sqli-lab",
                  "OUT": os.path.join("data", "live"), "SCHEMA": "wordpress", "USER": "wp",
                  "RESULT": os.path.join("results", "live_capture.json")},
    "redmine": {"SITE": "http://127.0.0.1:8087", "DB": "sqli-red-mysql", "WEB": "sqli-red-page", "NET": "sqli-red",
                "OUT": os.path.join("data", "live_redmine"), "SCHEMA": "redmine", "USER": "redmine",
                "RESULT": os.path.join("results", "live_redmine.json")},
}


def use(app):
    globals().update(APPS[app], APP=app, STATE=os.path.join(APPS[app]["OUT"], "lab.json"))


use("wordpress")
SQLMAP = os.path.join("data", "raw", "sqlmap_pkg", "sqlmap", "sqlmap.py")
TEMPLATES = 24
SLOT = re.compile(r"(?<![\w'])[A-Za-z_`][\w.`]*\s*(?:=|<=|>=|<|>|\bLIKE\b|\bIN\s*\()\s*(?:'((?:[^'\\]|\\.)*)'|(\d+)\b)",
                  re.I)


def slots(sql):
    """Every literal compared with a column after WHERE, as (prefix, original, suffix, kind)."""
    where = re.search(r"\bWHERE\b", sql, re.I)
    out = []
    for m in SLOT.finditer(sql, where.end()) if where else ():
        group = 1 if m.group(1) is not None else 2
        a, b = m.span(group)
        out.append((sql[:a], sql[a:b], sql[b:], "string" if group == 1 else "number"))
    return out


def injected(sql, templates):
    """(template index, value) when sql is a template with something put in its slot; longest template wins."""
    best = None
    for i, (prefix, _, suffix, _) in enumerate(templates):
        if len(sql) >= len(prefix) + len(suffix) and sql.startswith(prefix) and sql.endswith(suffix):
            if best is None or len(prefix) + len(suffix) > best[0]:
                best = (len(prefix) + len(suffix), i, sql[len(prefix):len(sql) - len(suffix)])
    return best and best[1:]


def is_attack(value, original, kind):
    """A value without a quote or backslash is inert inside a string; a single token is inert as a number."""
    if value == original:
        return False
    if kind == "string":
        return "'" in value or "\\" in value
    return not re.fullmatch(r"\s*-?[\w.]*\s*", value)


def containment(values, references):
    """Share of each value's character trigrams found in the single closest reference. Unlike Jaccard it is not
    pushed down when a short value sits inside a long statement."""
    import numpy as np
    from sklearn.feature_extraction.text import CountVectorizer

    vectorizer = CountVectorizer(analyzer="char", ngram_range=(3, 3), binary=True).fit([*values, *references])
    a, b = (vectorizer.transform(x).astype(np.float32) for x in (values, references))
    own = np.maximum(np.asarray(a.sum(1)).ravel(), 1)
    best = [(a[i:i + 200] @ b.T).toarray().max(1) for i in range(0, len(values), 200)]
    return np.concatenate(best) / own


def docker(*args, text=None):
    done = subprocess.run(["docker", *args], input=text, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        raise RuntimeError(f"docker {args[0]}: {done.stderr.strip()}")
    return done.stdout


def sql(statement):
    return docker("exec", "-i", DB, "mysql", "-uroot", "-N", "--raw", text=statement)


def wait(check, what, seconds=180):
    end = time.time() + seconds
    while time.time() < end:
        try:
            check()
            return
        except (RuntimeError, OSError):
            time.sleep(2)
    raise TimeoutError(what)


class Visitor:
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.nonce = None

    def get(self, path, form=None, body=None):
        headers = {"User-Agent": "Mozilla/5.0"}
        if self.nonce:
            headers["X-WP-Nonce"] = self.nonce
        data = urlencode(form).encode() if form is not None else None
        if body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        try:
            with self.opener.open(urllib.request.Request(SITE + path, data, headers), timeout=60) as reply:
                return reply.read().decode(errors="replace")
        except urllib.error.HTTPError as error:  # 404 pages and refused comments still ran their queries
            return error.read().decode(errors="replace")


def lab():
    os.makedirs(OUT, exist_ok=True)
    state = {k: secrets.token_urlsafe(16) for k in ("db", "lab", "admin")}
    with open(STATE, "w") as f:
        json.dump(state, f)
    docker("network", "create", NET)
    docker("run", "-d", "--name", DB, "--network", NET, "-e", "MYSQL_ALLOW_EMPTY_PASSWORD=yes",
           "-e", "MYSQL_DATABASE=wordpress", "mysql:8.0")
    wait(lambda: docker("exec", DB, "mysql", "-uroot", "-h127.0.0.1", "--protocol=tcp", "-e", "SELECT 1"), "mysql")
    sql(f"CREATE USER wp IDENTIFIED BY '{state['db']}'; GRANT ALL ON wordpress.* TO wp;"
        f"CREATE USER labweb IDENTIFIED BY '{state['lab']}'; GRANT SELECT ON wordpress.* TO labweb;"
        "SET GLOBAL max_execution_time = 4000;")
    docker("run", "-d", "--name", WEB, "--network", NET, "-p", "127.0.0.1:8085:80",
           "-e", f"WORDPRESS_DB_HOST={DB}", "-e", "WORDPRESS_DB_USER=wp", "-e", f"WORDPRESS_DB_PASSWORD={state['db']}",
           "-e", "WORDPRESS_DB_NAME=wordpress",
           "-e", "WORDPRESS_CONFIG_EXTRA=define('WP_HTTP_BLOCK_EXTERNAL', true);", "wordpress:php8.3-apache")
    visitor = Visitor()
    wait(lambda: visitor.get("/wp-admin/install.php"), "wordpress")
    time.sleep(3)
    visitor.get("/wp-admin/install.php?step=2", {
        "weblog_title": "Capture Lab", "user_name": "labadmin", "admin_password": state["admin"],
        "admin_password2": state["admin"], "pw_weak": "1", "admin_email": "lab@example.test", "Submit": "Install"})
    assert int(sql("SELECT COUNT(*) FROM wordpress.wp_users")) == 1, "WordPress did not install"
    print("lab ready at", SITE)


def sentences():
    """Natural prose to search for and post: standard-library docstrings."""
    out = []
    for name in sorted(m.name for m in pkgutil.iter_modules() if m.name in sys.stdlib_module_names):
        if name.startswith("_") or name in ("antigravity", "this", "idlelib", "tkinter", "turtle", "turtledemo"):
            continue
        try:
            module = import_module(name)
        except Exception:  # platform-specific modules
            continue
        for item in [module, *(v for v in vars(module).values() if inspect.isclass(v) or inspect.isfunction(v))]:
            for line in re.split(r"(?<=\.)\s+", " ".join((inspect.getdoc(item) or "").split())):
                if 20 < len(line) < 200:
                    out.append(line)
    return sorted(set(out))


def phraser(rng):
    """Prose, single words and awkward names for a scripted visitor to type."""
    text = sentences()
    words = sorted({w.strip(".,():;\"") for s in text for w in s.split()} - {""})
    names = ["O'Brien", "D'Angelo", "N'Diaye", "Smith", "Garcia", "Chen", "Patel", "Okafor", "union street",
             "select committee", "drop shadow", "order by date", "salt & pepper -- live", "1=1 puzzle"]

    def phrase():
        if rng.random() < 0.15:
            return rng.choice(names)
        line = rng.choice(text).split()
        start = rng.randrange(len(line))
        return " ".join(line[start:start + rng.choice([1, 1, 2, 2, 3, 5])]) if rng.random() < 0.6 else rng.choice(words)

    return phrase, text, names


def browse(actions=3000, seed=0):
    rng = random.Random(seed)
    phrase, text, names = phraser(rng)
    with open(STATE) as f:
        state = json.load(f)
    sql("SET GLOBAL log_output = 'TABLE'; TRUNCATE mysql.general_log; SET GLOBAL general_log = 1;")
    admin, public = Visitor(), Visitor()
    admin.get("/wp-login.php")
    admin.get("/wp-login.php", {"log": "labadmin", "pwd": state["admin"], "testcookie": "1"})
    admin.nonce = admin.get("/wp-admin/admin-ajax.php?action=rest-nonce").strip()
    assert re.fullmatch(r"[0-9a-f]{8,}", admin.nonce), "admin login failed"

    def rest(who, route, params=None, body=None):
        return who.get("/?" + urlencode({"rest_route": "/wp/v2/" + route, **(params or {})}), body=body)

    posts, categories, tags, users = [1], [1], [], ["labadmin"]

    def created(reply, into):
        found = re.search(r'^\{"id":(\d+)', reply)
        if found:
            into.append(int(found.group(1)))

    for i in range(12):
        created(rest(admin, "categories", body={"name": phrase()[:40]}), categories)
        created(rest(admin, "tags", body={"name": phrase()[:40]}), tags)
    for i in range(8):
        login = f"writer{i}"
        rest(admin, "users", body={"username": login, "email": f"{login}@example.test", "password": state["admin"],
                                    "last_name": rng.choice(names[:8]), "roles": ["author"]})
        users.append(login)

    def write():
        created(rest(admin, "posts", body={"title": phrase(), "content": " ".join(rng.sample(text, 3)),
                                            "status": rng.choice(["publish"] * 4 + ["draft"]),
                                            "categories": [rng.choice(categories)],
                                            "tags": rng.sample(tags, min(2, len(tags)))}), posts)

    for _ in range(60):
        write()
    post = lambda: rng.choice(posts)
    page = lambda: rng.randint(1, 6)
    orderby = lambda: rng.choice(["date", "title", "id", "modified", "slug"])
    order = lambda: rng.choice(["asc", "desc"])
    visits = [
        (14, lambda: public.get("/?" + urlencode({"s": phrase()}))),
        (8, lambda: public.get(f"/?p={post()}")),
        (4, lambda: public.get(f"/?cat={rng.choice(categories)}&paged={page()}")),
        (3, lambda: public.get(f"/?tag={quote(phrase().split()[0].lower())}")),
        (2, lambda: public.get(f"/?author={rng.randint(1, 9)}")),
        (2, lambda: public.get(f"/?m=2026{rng.randint(1, 12):02d}&paged={page()}")),
        (1, lambda: public.get("/?feed=rss2")),
        (3, lambda: public.get("/?" + urlencode({"name": phrase().lower().replace(" ", "-")}))),
        (8, lambda: rest(public, "posts", {"search": phrase(), "orderby": orderby(), "order": order(),
                                           "per_page": rng.randint(1, 30), "offset": rng.randint(0, 40)})),
        (4, lambda: rest(public, "categories", {"search": phrase().split()[0], "order": order()})),
        (3, lambda: rest(public, "comments", {"post": post(), "per_page": rng.randint(1, 20)})),
        (5, lambda: public.get("/wp-comments-post.php", {
            "comment": " ".join(rng.sample(text, 2)), "author": rng.choice(names), "comment_post_ID": post(),
            "email": f"reader{rng.randint(1, 500)}@example.test"})),
        (4, lambda: admin.get("/wp-admin/edit.php?" + urlencode({"s": phrase(), "post_status": rng.choice(
            ["all", "publish", "draft"]), "paged": page()}))),
        (3, lambda: admin.get("/wp-admin/users.php?" + urlencode({"s": rng.choice(users + names)}))),
        (3, lambda: admin.get("/wp-admin/edit-comments.php?" + urlencode({"s": phrase()}))),
        (2, lambda: admin.get("/wp-admin/edit-tags.php?" + urlencode({"taxonomy": rng.choice(
            ["category", "post_tag"]), "s": phrase().split()[0]}))),
        (2, lambda: admin.get("/wp-admin/upload.php?" + urlencode({"mode": "list", "s": phrase()}))),
        (3, lambda: rest(admin, "users", {"search": rng.choice(users + names), "orderby": rng.choice(["id", "name"])})),
        (3, write),
        (3, lambda: rest(admin, f"posts/{post()}", body={"title": phrase()})),
        (2, lambda: rest(admin, "comments", body={"post": post(), "content": rng.choice(text)})),
        (1, lambda: admin.get(f"/wp-admin/post.php?post={post()}&action=edit")),
    ]
    weights, calls = zip(*visits)
    for i in range(actions):
        rng.choices(calls, weights)[0]()
        if i % 250 == 249:
            print(f"{i + 1}/{actions} actions, {sql('SELECT COUNT(*) FROM mysql.general_log').strip()} log rows",
                  flush=True)


def log(user):
    """Statements one database user ran, in order."""
    rows = sql(f"SELECT HEX(argument) FROM mysql.general_log WHERE command_type = 'Query' "
               f"AND user_host LIKE '{user}[%' ORDER BY event_time")
    return [bytes.fromhex(line).decode("utf-8", "replace") for line in rows.split()]


PAGE = """<?php
// Deliberately injectable. Lives only in the throwaway lab container, with a read-only database user.
mysqli_report(MYSQLI_REPORT_OFF);
$t = json_decode(file_get_contents(__DIR__ . '/templates.json'), true)[(int)$_GET['t']];
$db = new mysqli('%s', 'labweb', '%s', '%s');
$r = $db->query($t[0] . $_GET['v'] . $t[2]);
if (!$r) { echo $db->error; exit; }
while ($row = $r->fetch_row()) echo htmlspecialchars(implode(' | ', $row)), "\\n";
echo 'rows ', $r->num_rows;
"""


def pick_templates(statements, rng):
    """WordPress's own SELECTs with one literal opened up, one per query shape, numbers and strings alike."""
    from .data import skeleton

    shapes = {}
    for s in statements:
        if s.lstrip().upper().startswith("SELECT") and "{" not in s and "mysql." not in s and len(s) < 1500:
            found = slots(s)
            if found:
                shapes.setdefault(skeleton(re.sub(r"'(?:[^'\\]|\\.)*'", "''", s)), found)
    keys = sorted(shapes)
    rng.shuffle(keys)
    chosen = [rng.choice(shapes[k]) for k in keys]
    by_kind = [[t for t in chosen if t[3] == kind] for kind in ("number", "string")]
    mixed = [t for pair in zip(*by_kind) for t in pair]
    return mixed[:TEMPLATES]


def attack(seed=0):
    with open(STATE) as f:
        state = json.load(f)
    templates = pick_templates(log(USER), random.Random(seed))
    assert templates, "browse first"
    with open(os.path.join(OUT, "templates.json"), "w", encoding="utf-8") as f:
        json.dump(templates, f)
    with open(os.path.join(OUT, "lab.php"), "w", encoding="utf-8") as f:
        f.write(PAGE % (DB, state["lab"], SCHEMA))
    for name in ("lab.php", "templates.json"):
        docker("cp", os.path.join(OUT, name), f"{WEB}:/var/www/html/{name}")
    docker("exec", WEB, "chmod", "644", "/var/www/html/lab.php", "/var/www/html/templates.json")
    sql("SET GLOBAL general_log = 1;")
    for i, (_, original, _, kind) in enumerate(templates):
        command = [sys.executable, os.path.abspath(SQLMAP), "-u", f"{SITE}/lab.php?t={i}&v={quote(original)}",
                   "-p", "v", "--dbms=MySQL", "--batch", "--level=2", "--risk=2", "--technique=BEUSQ", "--time-sec=1",
                   "--flush-session", "--current-user", "--current-db", "--disable-coloring", "-v", "0",
                   f"--output-dir={os.path.abspath(os.path.join(OUT, 'sqlmap'))}"]
        if i % 2:
            command.append("--tamper=" + ["space2comment", "randomcase", "between", "charencode"][i // 2 % 4])
        try:
            done = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=240)
            found = "is vulnerable" in done.stdout or "current user" in done.stdout
        except subprocess.TimeoutExpired:
            found = "timed out"
        print(f"template {i + 1}/{len(templates)} ({kind}): exploited={found}, "
              f"{sql('SELECT COUNT(*) FROM mysql.general_log').strip()} log rows", flush=True)


def ai_payloads():
    """The AI-written attacks that were held out from training."""
    import pandas as pd

    frame = pd.read_csv(os.path.join("data", "dataset_seed0.csv"))
    return frame[frame.eval_set == "zero_day"]["query"].astype(str).tolist()


def replay():
    with open(os.path.join(OUT, "templates.json"), encoding="utf-8") as f:
        templates = json.load(f)
    slot = {kind: [i for i, t in enumerate(templates) if t[3] == kind] for kind in ("number", "string")}
    sql("SET GLOBAL general_log = 1;")
    visitor = Visitor()
    for n, value in enumerate(ai_payloads()):
        kind = "number" if value.lstrip()[:1].isdigit() else "string"
        visitor.get("/lab.php?" + urlencode({"t": slot[kind][n % len(slot[kind])], "v": value}))
    print("replayed", len(ai_payloads()), "payloads")


def build(seed=0):
    import pandas as pd

    from .data import skeleton
    from .normalize import normalize

    with open(os.path.join(OUT, "templates.json"), encoding="utf-8") as f:
        templates = json.load(f)
    rows = [{"query": s, "label": 0, "template": -1, "value": ""} for s in log(USER)]
    skipped, replayed, written = 0, [], set(ai_payloads())
    for s in log("labweb"):
        found = injected(s, templates)
        if found and found[1] in written:
            if is_attack(found[1], templates[found[0]][1], templates[found[0]][3]):
                replayed.append({"query": s, "value": found[1]})
        elif found and is_attack(found[1], templates[found[0]][1], templates[found[0]][3]):
            rows.append({"query": s, "label": 1, "template": found[0], "value": found[1]})
        else:
            skipped += 1
    pd.DataFrame(replayed).drop_duplicates("query").to_csv(os.path.join(OUT, "replay.csv"), index=False)
    frame = pd.DataFrame(rows)
    counts = {"statements_logged": {"wordpress": int((frame.label == 0).sum()), "attack": int((frame.label == 1).sum()),
                                    "unsafe_page_not_attacks": skipped}}
    frame["normalized"] = frame["query"].map(normalize)
    executions = frame.normalized.map(frame.groupby("normalized").size())
    frame = frame.assign(executions=executions).drop_duplicates("normalized")
    seen = pd.read_csv(os.path.join("data", "dataset_seed0.csv"))["query"].astype(str)
    old = frame.normalized.isin(set(seen.map(normalize)))
    counts["distinct"] = {str(k): int(v) for k, v in frame.label.value_counts().items()}
    counts["removed_as_in_training_data"] = int(old.sum())
    frame = frame[~old]
    frame[frame.label == 0][["query", "executions"]].to_csv(os.path.join(OUT, "benign_all.csv"), index=False)
    n = int(frame.label.value_counts().min())
    frame = pd.concat([frame[frame.label == label].sample(n, random_state=seed) for label in (0, 1)])
    frame["skeleton"] = frame["query"].map(skeleton)
    counts["balanced_per_class"] = n
    counts["distinct_shapes"] = {str(k): int(v) for k, v in frame.groupby("label").skeleton.nunique().items()}
    counts["templates_attacked"] = int(frame[frame.label == 1].template.nunique())
    frame[["query", "label", "template", "value", "skeleton"]].to_csv(os.path.join(OUT, "live_capture.csv"),
                                                                            index=False)
    with open(os.path.join(OUT, "counts.json"), "w") as f:
        json.dump(counts, f, indent=2)
    print(json.dumps(counts, indent=2))


def score():
    import numpy as np
    import pandas as pd
    from sklearn.linear_model import LogisticRegression

    from . import modsec, retrain
    from .detector import Detector
    from .evaluate import MODEL_DIR, metrics, signature_scores
    from .data import skeleton
    from .normalize import normalize
    from .novelty import SIMILAR

    frame = pd.read_csv(os.path.join(OUT, "live_capture.csv"))
    benign = pd.read_csv(os.path.join(OUT, "benign_all.csv"))
    replayed = pd.read_csv(os.path.join(OUT, "replay.csv"))
    def load(path):
        detector = Detector.load(path)
        return lambda queries: retrain.score(detector, queries)

    model = load(MODEL_DIR)

    train = pd.read_csv(os.path.join("data", "dataset_seed0.csv"))
    train = train[train.split == "train"]
    shape = lambda q: np.array([[len(s), "select" in s.lower()] for s in q], dtype=float)
    shortcut = LogisticRegression(max_iter=1000).fit(shape(train["query"].astype(str)), train.label)
    scorers = {"semantiguard_seed0_frozen": model, "signature_rules": signature_scores,
               "length_and_select_shortcut": lambda q: shortcut.predict_proba(shape(q))[:, 1]}
    if APP != "wordpress":
        scorers["semantiguard_retrained_on_wordpress"] = load(retrain.MODEL_DIR)
    if modsec.available():
        # It is given whole SQL statements as a form field, which is not where a web firewall sits.
        scorers["modsecurity_crs_3.3_on_raw_sql"] = modsec.scores
    queries = frame["query"].astype(str).tolist()
    y = frame.label.to_numpy()
    one_per_shape = ~frame.skeleton.duplicated().to_numpy()
    everything = benign["query"].astype(str).tolist()
    verbs = benign["query"].str.split().str[0].str.upper().to_numpy()
    runs = benign.executions.to_numpy()
    shapes = benign["query"].map(retrain.shape)
    shared = np.zeros(len(benign), bool)
    if APP != "wordpress":  # statements of a shape the WordPress-retrained model has seen
        other = pd.read_csv(os.path.join(APPS["wordpress"]["OUT"], "benign_all.csv"))
        shared = shapes.isin(set(other["query"].map(retrain.shape))).to_numpy()
    # sqlmap's payload files were a training source, so also measure how much of each captured value they already held
    values = [skeleton(v) for v in frame[frame.label == 1]["value"].astype(str)]
    overlap = containment(values, [skeleton(q) for q in train[train.label == 1]["query"].astype(str)])
    fresh = overlap < SIMILAR
    with open(os.path.join(OUT, "counts.json")) as f:
        out = {"dataset": json.load(f), "threshold": 0.5, "rows": int(len(y)),
               "sqlmap_values_containment_median": float(np.median(overlap)),
               "sqlmap_values_containment_below_0.7": float(fresh.mean()), "systems": {}}
    columns = {}
    for name, scorer in scorers.items():
        p, flagged = scorer(queries), scorer(everything) > 0.5
        columns[name] = p
        by_shape = pd.Series(flagged).groupby(shapes.to_numpy()).mean()
        result = {"balanced": metrics(y, p, 0.5), "one_per_shape": metrics(y[one_per_shape], p[one_per_shape], 0.5),
                  "detected": float((p[y == 1] > 0.5).mean()),
                  "fpr_all_distinct_benign": float(flagged.mean()),
                  "fpr_weighted_by_executions": float((flagged * runs).sum() / runs.sum()),
                  "fpr_mean_over_shapes": float(by_shape.mean()),
                  "fpr_shapes_not_in_wordpress": float(flagged[~shared].mean()),
                  "fpr_by_verb": {v: {"statements": int((verbs == v).sum()), "fpr": float(flagged[verbs == v].mean())}
                                  for v in ("SELECT", "INSERT", "UPDATE", "DELETE")}}
        result["detected_ai_written_executed"] = float((scorer(replayed["query"].astype(str).tolist()) > 0.5).mean())
        if fresh.any():
            result["detected_sqlmap_containment_below_0.7"] = float((p[y == 1][fresh] > 0.5).mean())
        out["systems"][name] = result
    out["benign_distinct"], out["benign_executions"] = int(len(benign)), int(runs.sum())
    out["benign_shapes"] = int(shapes.nunique())
    out["benign_statements_with_a_wordpress_shape"] = int(shared.sum())
    out["ai_written_executed"] = int(len(replayed))
    frame.assign(**columns).to_csv(os.path.join(OUT, "scores.csv"), index=False)
    with open(RESULT, "w") as f:
        json.dump(out, f, indent=2)
    print(json.dumps(out, indent=2))


def down():
    for name in (WEB, DB):
        docker("rm", "-f", "-v", name)
    docker("network", "rm", NET)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["lab", "browse", "attack", "replay", "build", "score", "down"])
    parser.add_argument("--app", choices=sorted(APPS), default="wordpress")
    args = parser.parse_args()
    use(args.app)
    module = sys.modules[__name__]
    if args.app == "redmine" and args.step in ("lab", "browse", "down"):
        module = import_module("semantiguard.redmine")
    getattr(module, args.step)()


if __name__ == "__main__":
    from semantiguard.capture import main as run  # one module object, so redmine.py sees the chosen app

    run()
