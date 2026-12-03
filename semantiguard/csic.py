"""Cross-dataset test on CSIC 2010 (HTTP requests) with the saved seed-0 detector, which never saw it.

Usage: python -m semantiguard.csic. CSIC's anomalies are mostly NOT SQL injection (XSS, buffer overflow,
path tampering ...), so a low detection rate is expected from any SQL-only detector. Each parameter value is
scored on its own and a request takes its highest score.
"""
import json
import os
import urllib.request
from urllib.parse import parse_qsl, urlsplit

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from . import context, detector, modsec
from .evaluate import MODEL_DIR, metrics, signature_scores

PATH = os.path.join("data", "raw", "csic", "test.parquet")
URL = "https://huggingface.co/datasets/bridge4/CSIC2010_dataset_classification/resolve/main/data/test-00000-of-00001.parquet"


def values(request: str) -> list[str]:
    """Decoded parameter values from the URL and, for POST, the form body on the last line."""
    first = request.split(" HTTP/")[0]
    method, _, target = first.partition(" ")
    pairs = parse_qsl(urlsplit(target).query)
    if method == "POST" and "\n" in request:
        pairs += parse_qsl(request.rstrip("\n").rsplit("\n", 1)[1])
    return [value for _, value in pairs if value.strip()]


def per_request(rows, unique, score):
    table = dict(zip(unique, score))
    return np.array([max((table[v] for v in row), default=0.0) for row in rows])


def main():
    if not os.path.exists(PATH):
        os.makedirs(os.path.dirname(PATH), exist_ok=True)
        urllib.request.urlretrieve(URL, PATH)
    frame = pd.read_parquet(PATH)
    y = frame.label.to_numpy().astype(int)
    rows = [values(r) for r in frame.requests]
    unique = sorted({v for row in rows for v in row})
    model = detector.Detector.load(MODEL_DIR)
    endpoints = np.array(["form"] * len(unique))
    ctx = context.simulate(unique, endpoints, model.length_stats, seed=0)
    systems = {"semantiguard": model.score(unique, endpoints, ctx), "signature_rules": signature_scores(unique)}
    if modsec.available():
        systems["modsecurity_crs_3.3"] = modsec.scores(unique)
    out = {"requests": len(y), "anomalous": int(y.sum()), "unique_values": len(unique), "systems": {}}
    for name, score in systems.items():
        p = per_request(rows, unique, score)
        out["systems"][name] = metrics(y, p, 0.5) | {"detected": float((p[y == 1] > 0.5).mean()),
                                                     "auc": float(roc_auc_score(y, p))}
    with open(os.path.join("results", "csic2010.json"), "w") as f:
        json.dump(out, f, indent=2)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    assert values("POST /a?x=1 HTTP/1.1\\nHost: h\ny=a+b&z=%27") == ["1", "a b", "'"]
    main()
