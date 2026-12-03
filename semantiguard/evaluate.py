"""Train and score everything for each seed. Usage: python -m semantiguard.evaluate [--seeds 5]

Every weight, threshold and stopping point is chosen on validation rows; test rows are only scored.
Writes results/semantiguard.json, results/semantiguard_scores_seed0.csv and saves the seed-0 detector.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import time
from urllib.parse import unquote

import numpy as np
import pandas as pd
import tensorflow as tf
import torch
from scipy.sparse import csr_matrix, hstack
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, roc_auc_score
from tensorflow.keras.preprocessing.sequence import pad_sequences
from tensorflow.keras.preprocessing.text import Tokenizer

from model.ensemble import MAX_LEN, WEIGHTS
from model.preprocessing import clean_query, extract_features_batch
from model.train_dl import MAX_WORDS, build_lstm
from model.train_ml import build_models

from . import behaviour, context, data, detector, modsec, sqlbert
from .ast_features import features as ast_features
from .normalize import normalize

MODEL_DIR = os.path.join("data", "models", "semantiguard")
SIGNATURES = re.compile(
    r"union\s+(all\s+)?select|\b(or|and)\b\s+['\"]?(\w+)['\"]?\s*=\s*['\"]?\3\b|\bsleep\s*\(|pg_sleep|waitfor\s+delay|"
    r"benchmark\s*\(|information_schema|;\s*(drop|delete|insert|update|exec|shutdown)\b|extractvalue\s*\(|"
    r"updatexml\s*\(|xp_cmdshell|load_file\s*\(|into\s+(out|dump)file|['\"]\s*(or|and)\s|['\"]\s*(--|#)", re.I)


def signature_scores(queries):
    return np.array([float(bool(SIGNATURES.search(unquote(q)))) for q in queries])


def metrics(y, p, threshold):
    pred = (p > threshold).astype(int)
    tn, fp, _, _ = confusion_matrix(y, pred, labels=[0, 1]).ravel()
    return {"accuracy": float(accuracy_score(y, pred)), "f1": float(f1_score(y, pred)),
            "auc": float(roc_auc_score(y, p)), "fpr": float(fp / max(fp + tn, 1))}


def evaluate(df, p, threshold):
    """Main test metrics, detection rate per attack category, and the two never-trained-on sets."""
    test = (df.split == "test").to_numpy()
    main = test & (df.eval_set == "main").to_numpy()
    out = metrics(df.label.to_numpy()[main], p[main], threshold)
    for category in ("classic", "advanced", "obfuscated", "second_order"):
        rows = main & (df.category == category).to_numpy()
        out[f"detected_{category}"] = float((p[rows] > threshold).mean())
    for name in ("zero_day", "heldout_mutation"):
        rows = test & (df.eval_set == name).to_numpy()
        attacks, benign = rows & (df.label == 1).to_numpy(), rows & (df.label == 0).to_numpy()
        if attacks.any():
            out[f"detected_{name}"] = float((p[attacks] > threshold).mean())
        if benign.any():
            out[f"fpr_{name}"] = float((p[benign] > threshold).mean())
    return out


def tune(y, parts, rows):
    """(lgbm weight, alpha, threshold) with the best F1 on `rows`."""
    best = None
    for weight in np.linspace(0, 1, 21):
        for alpha in (0.0, 0.05, 0.1, 0.2, 0.3, 0.5):
            p = detector.fuse(*parts, weight, alpha)[rows]
            for threshold in np.linspace(0.05, 0.95, 19):
                score = f1_score(y[rows], p > threshold)
                if best is None or score > best[0]:
                    best = (score, float(weight), alpha, float(threshold))
    return best[1:]


def best_alpha(y, parts, rows):
    return max((0.0, 0.05, 0.1, 0.2, 0.3, 0.5), key=lambda a: f1_score(
        y[rows], detector.fuse(*parts, detector.PAPER_LGBM_WEIGHT, a)[rows] > detector.PAPER_THRESHOLD))


def previous_system(df, train, val, seed):
    """The project's ensemble as it stood (TF-IDF + 28 features, six models + LSTM), retrained on this data."""
    raw = df["query"].to_numpy().astype(str)
    text = np.array([clean_query(q) for q in raw])
    y = df.label.to_numpy()
    tfidf = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), max_features=5000, sublinear_tf=True)
    tfidf.fit(text[train])
    x = hstack([tfidf.transform(text), csr_matrix(extract_features_batch(text, raw))]).tocsr()
    probs = {}
    for name, model in build_models(seed).items():
        model.fit(x[train], y[train])
        probs[name.lower()] = (1 / (1 + np.exp(-model.decision_function(x))) if name == "LinearSVC"
                               else model.predict_proba(x)[:, 1])
    tokenizer = Tokenizer(num_words=MAX_WORDS, char_level=True)
    tokenizer.fit_on_texts(text[train])
    padded = pad_sequences(tokenizer.texts_to_sequences(text), maxlen=MAX_LEN)
    lstm = build_lstm()
    lstm.fit(padded[train], y[train], epochs=5, batch_size=64, validation_data=(padded[val], y[val]), verbose=0)
    probs["lstm"] = lstm.predict(padded, batch_size=512, verbose=0)[:, 0]
    ensemble = sum(WEIGHTS[n] * p for n, p in probs.items()) / sum(WEIGHTS[n] for n in probs)
    return {"random_forest": probs["randomforest"], "lstm": probs["lstm"], "previous_ensemble": ensemble}


def run_seed(seed, ast_cache):
    tf.keras.utils.set_random_seed(seed)
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    df = data.build(seed)
    y = df.label.to_numpy()
    queries = df["query"].astype(str).tolist()
    train, val = (df.split == "train").to_numpy(), (df.split == "val").to_numpy()
    # SQL-BERT and the profiles learn from part A of train, LightGBM from part B, so that LightGBM never sees
    # embeddings of rows SQL-BERT was fitted on.
    part_a = train & np.array([int(hashlib.sha256(f"{seed}ab{g}".encode()).hexdigest()[:4], 16) < 0.6 * 65536
                               for g in df.group])
    part_b = train & ~part_a

    texts = [normalize(q) for q in queries]
    weak = np.array([sqlbert.intent(q, label) for q, label in zip(queries, y)])
    endpoints = behaviour.assign_endpoints(weak, y, rng)
    benign_a = part_a & (y == 0)
    lengths = pd.Series([len(q) for q in queries])[benign_a].groupby(endpoints[benign_a])
    length_stats = {name: (float(g.mean()), float(g.std(ddof=0))) for name, g in lengths}
    ctx = context.simulate(queries, endpoints, length_stats, seed)
    for q in queries:
        if q not in ast_cache:
            ast_cache[q] = ast_features(q)
    ast = np.array([ast_cache[q] for q in queries], dtype=np.float32)

    scores, thresholds, info = {}, {}, {"rows": len(df), "train_a": int(part_a.sum()), "train_b": int(part_b.sum())}
    for variant, base in (("sqlbert", sqlbert.MLM_DIR), ("plain_bert", sqlbert.BASE)):
        start = time.time()
        model, tokenizer = sqlbert.train_intent([texts[i] for i in np.flatnonzero(part_a)], weak[part_a].tolist(),
                                                base=base, seed=seed)
        probs, embeddings = sqlbert.encode(model, tokenizer, texts)
        test_main = ((df.split == "test") & (df.eval_set == "main")).to_numpy()
        info[f"{variant}_intent_macro_f1"] = float(f1_score(weak[test_main], probs[test_main].argmax(1),
                                                            average="macro"))
        info[f"{variant}_train_seconds"] = time.time() - start
        profiles = behaviour.Profiles().fit(embeddings[benign_a], probs[benign_a], endpoints[benign_a], seed)
        surprise, mismatch, sharpness = profiles.score(embeddings, probs, endpoints)
        x = np.hstack([ast, embeddings, surprise[:, None], ctx]).astype(np.float32)
        p_bert = probs[:, sqlbert.ADVERSARIAL].sum(1)

        def lgbm_on(columns, rows=part_b):
            model_ = detector.train_lgbm(x[rows][:, columns], y[rows], x[val][:, columns], y[val], seed)
            return model_, model_.predict_proba(x[:, columns])[:, 1]

        every = np.arange(160)
        lgbm, p_lgbm = lgbm_on(every)
        parts = (p_lgbm, p_bert, mismatch, sharpness)
        alpha = best_alpha(y, parts, val)
        full = detector.fuse(*parts, detector.PAPER_LGBM_WEIGHT, alpha)
        if variant == "plain_bert":
            scores["ablation_plain_bert"] = full
            continue

        info.update(cold_endpoints=profiles.cold, alpha=alpha,
                    endpoint_counts={n: int((endpoints[benign_a] == n).sum()) for n in behaviour.NAMES})
        test = (df.split == "test").to_numpy() & (df.eval_set == "main").to_numpy()
        info["auc_gmm_alone"] = float(roc_auc_score(y[test], surprise[test]))
        info["auc_mismatch_alone"] = float(roc_auc_score(y[test], mismatch[test]))
        scores["semantiguard"] = full
        scores["ablation_no_imd"] = detector.fuse(*parts, detector.PAPER_LGBM_WEIGHT, 0.0)
        scores["sqlbert_alone"] = p_bert
        scores["lightgbm_160_alone"] = p_lgbm
        for name in ("ast", "semantic", "gmm", "context"):
            keep = np.delete(every, np.r_[detector.COLUMNS[name]])
            p = lgbm_on(keep)[1]
            scores[f"ablation_no_{name}_features"] = detector.fuse(
                p, p_bert, mismatch, sharpness, detector.PAPER_LGBM_WEIGHT, alpha)
        scores["lightgbm_only_baseline"] = lgbm_on(np.r_[detector.COLUMNS["ast"], detector.COLUMNS["context"]],
                                                   train)[1]
        weight, tuned_alpha, threshold = tune(y, parts, val)
        scores["semantiguard_val_tuned"] = detector.fuse(*parts, weight, tuned_alpha)
        thresholds["semantiguard_val_tuned"] = threshold
        info["tuned"] = {"lgbm_weight": weight, "alpha": tuned_alpha, "threshold": threshold}
        if seed == 0:
            detector.Detector(model, tokenizer, profiles, lgbm, length_stats, alpha).save(MODEL_DIR)
            pd.DataFrame({"endpoint": endpoints, "split": df.split, "eval_set": df.eval_set, "label": y,
                          "query": queries}).to_csv(os.path.join("data", "endpoints_seed0.csv"), index=False)
        del model
        torch.cuda.empty_cache()

    scores.update(previous_system(df, train, val, seed))
    scores["signature_rules"] = signature_scores(queries)
    if modsec.available():
        crs = np.zeros(len(queries))
        crs[~train & ~val] = modsec.scores(df["query"][~train & ~val].astype(str))
        scores["modsecurity_crs_3.3"] = crs
    results = {name: evaluate(df, p, thresholds.get(name, 0.5)) for name, p in scores.items()}
    if seed == 0:
        table = df[["query", "label", "category", "eval_set", "split"]].copy()
        for name, p in scores.items():
            table[name] = p
        table[table.split == "test"].to_csv(os.path.join("results", "semantiguard_scores_seed0.csv"), index=False)
    return results, info


def summarise(runs):
    return {name: {m: [float(np.mean([r[name][m] for r in runs])), float(np.std([r[name][m] for r in runs]))]
                   for m in runs[0][name]} for name in runs[0]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", type=int, default=5)
    parser.add_argument("--out", default=os.path.join("results", "semantiguard.json"))
    args = parser.parse_args()
    commit = subprocess.check_output(["git", "describe", "--always", "--dirty"], text=True).strip()
    os.makedirs("results", exist_ok=True)
    runs, infos, ast_cache = [], [], {}
    for seed in range(args.seeds):
        start = time.time()
        results, info = run_seed(seed, ast_cache)
        runs.append(results)
        infos.append(info)
        # Rewritten after every seed, so a late crash loses nothing.
        with open(args.out, "w") as f:
            json.dump({"commit": commit, "seeds": len(runs), "context": "simulated", "endpoints": "simulated",
                       "mean_std": summarise(runs), "info": infos, "runs": runs}, f, indent=2)
        print(f"seed {seed} done in {time.time() - start:.0f}s: accuracy "
              f"{results['semantiguard']['accuracy']:.4f}", flush=True)
    print(f"\n{'system':34}{'acc %':>8}{'F1':>8}{'AUC':>8}{'FPR %':>8}{'obf %':>8}{'zero %':>8}{'heldout %':>11}")
    for name, m in summarise(runs).items():
        print(f"{name:34}{100 * m['accuracy'][0]:8.2f}{m['f1'][0]:8.4f}{m['auc'][0]:8.4f}{100 * m['fpr'][0]:8.2f}"
              f"{100 * m['detected_obfuscated'][0]:8.2f}"
              f"{100 * m.get('detected_zero_day', [float('nan')])[0]:8.2f}"
              f"{100 * m['detected_heldout_mutation'][0]:11.2f}")


if __name__ == "__main__":
    main()
