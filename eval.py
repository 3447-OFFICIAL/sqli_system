"""Baseline of the current pipeline: retrain for every seed, score on a held-out test set.

Never loads or writes saved_models/. Usage: python eval.py [--seeds 5]
"""
import argparse
import json
import os
import subprocess

import numpy as np
import tensorflow as tf
from scipy.sparse import csr_matrix, hstack
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, roc_auc_score
from sklearn.model_selection import train_test_split
from tensorflow.keras.preprocessing.sequence import pad_sequences
from tensorflow.keras.preprocessing.text import Tokenizer

from model.dataset import load_data
from model.ensemble import MAX_LEN, WEIGHTS
from model.preprocessing import extract_features_batch
from model.train_dl import MAX_WORDS, build_lstm
from model.train_ml import build_models
from model.validation import StructuralIntegrityCheck

# What ensemble.py added to every query before the IMD fix (defect 1); kept to compare before and after.
IMD_PROB, IMD_WEIGHT = 0.85, 0.4


def combine(probs, imd=False):
    total = sum(WEIGHTS[n] for n in probs)
    summed = sum(WEIGHTS[n] * p for n, p in probs.items())
    if imd:
        total, summed = total + IMD_WEIGHT, summed + IMD_PROB * IMD_WEIGHT
    return summed / total


def score(y, p):
    pred = (p > 0.5).astype(int)
    tn, fp, _, _ = confusion_matrix(y, pred, labels=[0, 1]).ravel()
    return {
        "accuracy": float(accuracy_score(y, pred)),
        "f1": float(f1_score(y, pred)),
        "auc": float(roc_auc_score(y, p)),
        "fpr": float(fp / (fp + tn)),
    }


def dedupe(df):
    """Drop queries identical after cleaning; drop those that carry both labels."""
    conflicting = df.groupby("cleaned_query")["Label"].transform("nunique") > 1
    out = df[~conflicting].drop_duplicates("cleaned_query").reset_index(drop=True)
    return out, {"rows_loaded": len(df), "label_conflict_rows": int(conflicting.sum()), "rows_used": len(out),
                 "attack_rows_used": int(out["Label"].astype(int).sum())}


def run_seed(df, seed):
    tf.keras.utils.set_random_seed(seed)
    y = df["Label"].to_numpy().astype(int)
    train, rest = train_test_split(np.arange(len(df)), test_size=0.30, random_state=seed, stratify=y)
    val, test = train_test_split(rest, test_size=0.50, random_state=seed, stratify=y[rest])
    text = df["cleaned_query"].to_numpy().astype(str)

    tfidf = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), max_features=5000, sublinear_tf=True)
    tfidf.fit(text[train])

    raw = df["Query"].to_numpy().astype(str)

    def features(idx):
        return hstack([tfidf.transform(text[idx]), csr_matrix(extract_features_batch(text[idx], raw[idx]))]).tocsr()

    x_train, x_test = features(train), features(test)
    probs = {}
    for name, model in build_models(seed).items():
        model.fit(x_train, y[train])
        if name == "LinearSVC":
            probs[name.lower()] = 1.0 / (1.0 + np.exp(-model.decision_function(x_test)))
        else:
            probs[name.lower()] = model.predict_proba(x_test)[:, 1]

    tokenizer = Tokenizer(num_words=MAX_WORDS, char_level=True)
    tokenizer.fit_on_texts(text[train])

    def padded(idx):
        return pad_sequences(tokenizer.texts_to_sequences(text[idx]), maxlen=MAX_LEN)

    lstm = build_lstm()
    lstm.fit(padded(train), y[train], epochs=5, batch_size=64,
             validation_data=(padded(val), y[val]), verbose=0)
    probs["lstm"] = lstm.predict(padded(test), batch_size=512, verbose=0)[:, 0]

    sic = StructuralIntegrityCheck()
    blocked = np.array([sic.validate(q)["is_high_risk"] for q in raw[test]])

    results = {name: score(y[test], p) for name, p in probs.items()}
    results["ensemble_without_imd"] = score(y[test], combine(probs))
    results["ensemble_with_imd_bug"] = score(y[test], combine(probs, imd=True))
    results["api_as_shipped"] = score(y[test], np.where(blocked, 1.0, combine(probs, imd=True)))
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default="data/SQL_Dataset.csv")
    parser.add_argument("--seeds", type=int, default=5)
    parser.add_argument("--out", default="results/baseline.json")
    args = parser.parse_args()

    # Self-check: a unanimous 0 vote becomes 0.34 / 1.4 once the IMD bug is added.
    zeros = {name: 0.0 for name in WEIGHTS}
    assert combine(zeros) == 0 and abs(combine(zeros, imd=True) - 0.34 / 1.4) < 1e-9

    # Read before the slow part so the number names the code that was imported.
    commit = subprocess.check_output(["git", "describe", "--always", "--dirty"], text=True).strip()
    df, data_info = dedupe(load_data(args.data))
    print(data_info, flush=True)
    runs = []
    for seed in range(args.seeds):
        runs.append(run_seed(df, seed))
        print(f"seed {seed} done: ensemble accuracy {runs[-1]['ensemble_without_imd']['accuracy']:.4f}", flush=True)

    summary = {
        system: {m: [float(np.mean([r[system][m] for r in runs])), float(np.std([r[system][m] for r in runs]))]
                 for m in runs[0][system]}
        for system in runs[0]
    }
    os.makedirs("results", exist_ok=True)
    with open(args.out, "w") as f:
        json.dump({"commit": commit, "data": data_info, "seeds": args.seeds, "split": "70/15/15",
                   "mean_std": summary, "runs": runs}, f, indent=2)

    print(f"\n{'system':24}{'accuracy %':>16}{'F1':>18}{'AUC':>18}{'FPR %':>14}")
    for system, m in summary.items():
        print(f"{system:24}{100 * m['accuracy'][0]:9.2f} +-{100 * m['accuracy'][1]:.2f}"
              f"{m['f1'][0]:12.4f} +-{m['f1'][1]:.4f}{m['auc'][0]:10.4f} +-{m['auc'][1]:.4f}"
              f"{100 * m['fpr'][0]:8.2f} +-{100 * m['fpr'][1]:.2f}")


if __name__ == "__main__":
    main()
