"""Retrain with part of the captured traffic and test on query shapes the model never saw.

    python -m semantiguard.retrain            five folds, three variants -> results/live_retrain.json
    python -m semantiguard.retrain --final    one model on the benchmark plus all captured traffic
    python -m semantiguard.retrain --app redmine    the same five folds on the Redmine capture

The captured statements are split into five folds by query shape (literals and list lengths blanked); an attack
travels with the shape of the query it was injected into. Every statement is scored once, by a model that saw no
statement of its shape. Variants: `legitimate` adds only captured legitimate statements to training (what a site
owner has); `legitimate_and_attacks` adds the captured attacks of the training shapes too;
`legitimate_and_injected` instead splices attack payloads from the benchmark's training split into the captured
legitimate statements of the training shapes (synthetic, never executed; also something a site owner can do). The
third variant was added after seeing the results of the first two on the same folds.
The benchmark is data.build(0), so results are comparable with seed 0 in results/semantiguard.json.
"""
import argparse
import hashlib
import json
import os
import re
import time

import numpy as np
import pandas as pd

from . import capture
from .data import skeleton
from .manifest import write as write_manifest

K = 5
PER_SHAPE = 50  # training rows taken from one shape, so a few very frequent queries do not dominate
MODEL_DIR = os.path.join("data", "models", "semantiguard_live")


def shape(sql):
    s = skeleton(re.sub(r"'(?:[^'\\]|\\.)*'", "''", sql))
    return re.sub(r"(0|'')(?:\s*,\s*(?:0|''))+", r"\1", s)


def folds(frame, k, seed):
    """A fold per row: shapes that carry attacks are spread evenly, the rest balance the statement counts."""
    rng = np.random.default_rng(seed)
    sizes = frame.groupby("shape").size()
    attacked = sorted(set(frame[frame.label == 1]["shape"]))
    rng.shuffle(attacked)
    chosen = {s: i % k for i, s in enumerate(attacked)}
    load = np.zeros(k)
    for s, f in chosen.items():
        load[f] += sizes[s]
    for s in sizes.drop(attacked).sample(frac=1, random_state=seed).sort_values(ascending=False, kind="stable").index:
        chosen[s] = int(load.argmin())
        load[chosen[s]] += sizes[s]
    return frame["shape"].map(chosen)


def captured():
    """All captured statements: legitimate (with execution counts), attacks, and the executed AI-written attacks."""
    with open(os.path.join(capture.OUT, "templates.json"), encoding="utf-8") as f:
        templates = json.load(f)
    family = [shape(p + original + s) for p, original, s, _ in templates]
    benign = pd.read_csv(os.path.join(capture.OUT, "benign_all.csv")).assign(label=0, origin="legitimate")
    benign["shape"] = benign["query"].map(shape)
    attacks = pd.read_csv(os.path.join(capture.OUT, "live_capture.csv"))
    attacks = attacks[attacks.label == 1].assign(origin="sqlmap", executions=1)
    attacks["shape"] = [family[t] for t in attacks.template]
    replayed = pd.read_csv(os.path.join(capture.OUT, "replay.csv")).assign(label=1, origin="ai_written", executions=1)
    from .capture import injected

    replayed["shape"] = [family[injected(q, templates)[0]] for q in replayed["query"]]
    columns = ["query", "label", "origin", "shape", "executions"]
    return pd.concat([benign[columns], attacks[columns], replayed[columns]], ignore_index=True)


def validation(name):
    return int(hashlib.sha256(f"val{name}".encode()).hexdigest()[:4], 16) < 0.12 * 65536


def payloads(base):
    """Attack rows of the benchmark's training split that read like something typed into a field."""
    keep = (base.split == "train") & (base.label == 1) & (base.get("eval_set", "main") != "stacked")
    q = base[keep]["query"].astype(str)
    return q[(q.str.len() < 200) & q.str.match(r"""\s*(?:-?\d+|[\w.@%-]{0,20}['"])""")].tolist()


def injections(statements, values, n, seed=0):
    """Up to n synthetic attacks: a payload put where a literal of one of these statements was."""
    from .capture import is_attack, slots

    rng = np.random.default_rng(seed)
    found = [slot for s in statements for slot in slots(s)]
    pools = {kind: [s for s in found if s[3] == kind] for kind in ("number", "string")}
    out = {}
    for i in rng.permutation(len(values)):
        kind = "number" if values[i].lstrip()[:1].isdigit() else "string"
        if pools[kind] and len(out) < n:
            prefix, original, suffix, _ = pools[kind][rng.integers(len(pools[kind]))]
            if is_attack(values[i], original, kind):
                out[prefix + values[i] + suffix] = shape(prefix + original + suffix)
    return pd.DataFrame({"query": list(out), "label": 1, "shape": list(out.values()), "origin": "injected",
                         "executions": 1})


def additions(live, rows, variant, base=None, injected_ratio=0.5):
    """Training and validation rows taken from the captured traffic, in the benchmark's columns.

    `injected_ratio` controls how many synthetic injected attacks are added relative to captured benign rows
    for the `legitimate_and_injected` variant (default 0.5, raised from 0.25 to reduce recall collapse).
    """
    take = live[rows & (live.origin != "ai_written")]
    if variant != "legitimate_and_attacks":
        take = take[take.label == 0]
    take = take.sample(frac=1, random_state=0).groupby(["shape", "label"]).head(PER_SHAPE)
    if variant == "legitimate_and_injected":
        n_injected = max(1, int(round(len(take) * injected_ratio)))
        take = pd.concat([take, injections(take["query"].tolist(), payloads(base), n_injected)], ignore_index=True)
    return pd.DataFrame({"query": take["query"], "label": take.label, "source": "live_" + take.origin,
                         "category": np.where(take.label == 1, "classic", "benign"), "group": take["shape"],
                         "split": np.where(take["shape"].map(validation), "val", "train"), "eval_set": "live"})


def train(base, extra, seed=0):
    """The full system as evaluate.run_seed builds it; captured rows get the endpoint `unknown`, as at run time."""
    import torch

    from . import behaviour, context, detector, sqlbert
    from .ast_features import features
    from .evaluate import best_alpha
    from .normalize import normalize

    torch.manual_seed(seed)
    df = pd.concat([base, extra], ignore_index=True)
    y = df.label.to_numpy()
    queries = df["query"].astype(str).tolist()
    fit, val = (df.split == "train").to_numpy(), (df.split == "val").to_numpy()
    part_a = fit & np.array([int(hashlib.sha256(f"{seed}ab{g}".encode()).hexdigest()[:4], 16) < 0.6 * 65536
                             for g in df.group])
    part_b = fit & ~part_a
    texts = [normalize(q) for q in queries]
    weak = np.array([sqlbert.intent(q, label) for q, label in zip(queries, y)])
    endpoints = behaviour.assign_endpoints(weak, y, np.random.default_rng(seed))
    endpoints[(df.eval_set == "live").to_numpy()] = "unknown"
    benign_a = part_a & (y == 0)
    lengths = pd.Series([len(q) for q in queries])[benign_a].groupby(endpoints[benign_a])
    length_stats = {name: (float(g.mean()), float(g.std(ddof=0))) for name, g in lengths}
    ctx = context.simulate(queries, endpoints, length_stats, seed)
    model, tokenizer = sqlbert.train_intent([texts[i] for i in np.flatnonzero(part_a)], weak[part_a].tolist(),
                                            seed=seed)
    probs, embeddings = sqlbert.encode(model, tokenizer, texts)
    profiles = behaviour.Profiles().fit(embeddings[benign_a], probs[benign_a], endpoints[benign_a], seed)
    surprise, mismatch, sharpness = profiles.score(embeddings, probs, endpoints)
    x = np.hstack([np.array([features(q) for q in queries]), embeddings, surprise[:, None], ctx]).astype(np.float32)
    lgbm = detector.train_lgbm(x[part_b], y[part_b], x[val], y[val], seed)
    parts = (lgbm.predict_proba(x)[:, 1], probs[:, sqlbert.ADVERSARIAL].sum(1), mismatch, sharpness)
    alpha = best_alpha(y, parts, val)
    scored = detector.fuse(*parts, detector.PAPER_LGBM_WEIGHT, alpha)
    return detector.Detector(model, tokenizer, profiles, lgbm, length_stats, alpha), df, scored


def score(system, queries):
    from . import context

    endpoints = ["unknown"] * len(queries)
    ctx = context.simulate(queries, endpoints, system.length_stats)
    return np.concatenate([system.score(queries[i:i + 2000], endpoints[i:i + 2000], ctx[i:i + 2000])
                           for i in range(0, len(queries), 2000)])


def on_live(live, p, seed=0):
    from .evaluate import metrics

    flagged = p > 0.5
    benign, attack = (live.label == 0).to_numpy(), (live.origin == "sqlmap").to_numpy()
    ai = (live.origin == "ai_written").to_numpy()
    verbs = live["query"].str.split().str[0].str.upper().to_numpy()
    legit = live[benign].assign(flagged=flagged[benign])
    # balanced set for the threshold-free figure: every sqlmap attack and as many legitimate statements
    sample = np.random.default_rng(seed).choice(np.flatnonzero(benign), int(attack.sum()), replace=False)
    both = np.r_[sample, np.flatnonzero(attack)]
    return {"detected_sqlmap": float(flagged[attack].mean()), "detected_ai_written": float(flagged[ai].mean()),
            "fpr_distinct": float(flagged[benign].mean()),
            "fpr_weighted_by_executions": float((legit.flagged * legit.executions).sum() / legit.executions.sum()),
            "fpr_mean_over_shapes": float(legit.groupby("shape").flagged.mean().mean()),
            "auc_balanced": metrics(live.label.to_numpy()[both], p[both], 0.5)["auc"],
            "fpr_by_verb": {v: {"statements": int((benign & (verbs == v)).sum()),
                                "shapes": int(live[benign & (verbs == v)]["shape"].nunique()),
                                "fpr": float(flagged[benign & (verbs == v)].mean())}
                            for v in ("SELECT", "INSERT", "UPDATE", "DELETE")}}


def main():
    import torch

    from . import data
    from .detector import Detector
    from .evaluate import MODEL_DIR as FROZEN, evaluate

    parser = argparse.ArgumentParser()
    parser.add_argument("--final", action="store_true")
    parser.add_argument("--variants", nargs="+", default=["legitimate", "legitimate_and_attacks",
                                                          "legitimate_and_injected"])
    parser.add_argument("--app", choices=sorted(capture.APPS), default="wordpress")
    parser.add_argument("--out", help="Result file (default results/live_retrain[_app].json); variants are merged into it")
    parser.add_argument("--injected-ratio", type=float, default=0.5,
                        help="Ratio of synthetic injected attacks to captured benign rows (legitimate_and_injected)")
    parser.add_argument("--model-out", help="With --final: folder for the model (default data/models/semantiguard_live[_app])")
    args = parser.parse_args()
    capture.use(args.app)
    live, base = captured(), data.build(0)
    fold = folds(live, K, 0)
    if args.final:
        system, _, _ = train(base, additions(live, np.ones(len(live), bool), "legitimate_and_injected", base,
                                             injected_ratio=args.injected_ratio))
        folder = args.model_out or (MODEL_DIR if args.app == "wordpress" else f"{MODEL_DIR}_{args.app}")
        system.save(folder)
        write_manifest(folder, app=args.app, variant="legitimate_and_injected")
        print("saved", folder)
        return
    suffix = "" if args.app == "wordpress" else "_" + args.app
    result = args.out or os.path.join("results", f"live_retrain{suffix}.json")
    kept = {}
    if os.path.exists(result):
        with open(result) as handle:
            kept = json.load(handle)["variants"]
    out = {"folds": K, "rows_per_shape_in_training": PER_SHAPE, "threshold": 0.5,
           "legitimate_statements": int((live.label == 0).sum()), "shapes": int(live["shape"].nunique()),
           "sqlmap_attacks": int((live.origin == "sqlmap").sum()),
           "ai_written_attacks": int((live.origin == "ai_written").sum()),
           "before": on_live(live, score(Detector.load(FROZEN), live["query"].astype(str).tolist())), "variants": kept}
    for variant in args.variants:
        pooled, bench, per_fold = np.full(len(live), np.nan), [], []
        for f in range(K):
            start = time.time()
            test = (fold == f).to_numpy()
            extra = additions(live, ~test, variant, base, injected_ratio=args.injected_ratio)
            assert not set(extra.group) & set(live[test]["shape"]), "shape leak"
            system, df, p = train(base, extra)
            pooled[test] = score(system, live[test]["query"].astype(str).tolist())
            bench.append(evaluate(df.iloc[:len(base)], p[:len(base)], 0.5))
            per_fold.append({"test_statements": int(test.sum()), "added_to_training": int(len(extra)),
                             "added_attacks": int(extra.label.sum()),
                             "fpr": float((pooled[test & (live.label == 0).to_numpy()] > 0.5).mean())})
            print(f"{variant} fold {f}: {per_fold[-1]} ({time.time() - start:.0f}s)", flush=True)
            del system
            torch.cuda.empty_cache()
        assert not np.isnan(pooled).any()
        out["variants"][variant] = {
            "live": on_live(live, pooled), "folds": per_fold,
            "benchmark_mean_std": {m: [float(np.mean([b[m] for b in bench])), float(np.std([b[m] for b in bench]))]
                                   for m in bench[0]}}
        live.assign(**{variant: pooled}).to_csv(os.path.join(capture.OUT, f"retrain_{variant}.csv"), index=False)
        with open(result, "w") as handle:
            json.dump(out, handle, indent=2)
    with open(os.path.join("results", "semantiguard.json")) as handle:
        out["benchmark_before_seed0"] = json.load(handle)["runs"][0]["semantiguard"]
    with open(result, "w") as handle:
        json.dump(out, handle, indent=2)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
