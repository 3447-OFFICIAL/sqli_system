"""How much of the headline detection rests on look-alikes and on the normaliser? Uses the seed-0 scores.

Usage: python -m semantiguard.novelty (after evaluate). Writes results/novelty.json.
"""
import json
import os

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import CountVectorizer

from . import data
from .normalize import normalize

SYSTEMS = ("semantiguard", "previous_ensemble", "random_forest", "lstm", "modsecurity_crs_3.3", "signature_rules")
SIMILAR = 0.7


def nearest_similarity(queries, references):
    """Highest character-trigram Jaccard similarity of each query to any reference."""
    vectorizer = CountVectorizer(analyzer="char", ngram_range=(3, 3), binary=True).fit([*queries, *references])
    a_q, b = (vectorizer.transform(x).astype(np.float32) for x in (queries, references))
    size_a, size_b = np.asarray(a_q.sum(1)).ravel(), np.asarray(b.sum(1)).ravel()
    best = np.zeros(len(queries))
    for start in range(0, len(queries), 200):
        shared = (a_q[start:start + 200] @ b.T).toarray()
        union = size_a[start:start + 200, None] + size_b[None, :] - shared
        best[start:start + 200] = (shared / np.maximum(union, 1)).max(1)
    return best


def main():
    frame = data.build(0)
    scores = pd.read_csv(os.path.join("results", "semantiguard_scores_seed0.csv"))
    test = scores.merge(frame[["query", "source"]].drop_duplicates("query"), on="query", how="left")
    assert test.source.notna().all(), "scores and dataset do not match"
    systems = [s for s in SYSTEMS if s in test]

    def rates(rows):
        return {"rows": len(rows)} | {s: float((rows[s] > 0.5).mean()) for s in systems}

    unseen = test[(test.eval_set == "zero_day") & (test.label == 1)].reset_index(drop=True)
    train = [normalize(q) for q in frame[(frame.split == "train") & (frame.label == 1)]["query"]]
    similarity = nearest_similarity([normalize(q) for q in unseen["query"]], train)
    out = {"seed": 0, "ai_written": {"all": rates(unseen),
                                     f"similarity_below_{SIMILAR}": rates(unseen[similarity < SIMILAR]),
                                     "similarity_at_or_above": rates(unseen[similarity >= SIMILAR]),
                                     "median_similarity_to_training_attacks": float(np.median(similarity))}}
    attacks = test[test.source.str.startswith("mutation:") & (test.label == 1)]
    out["by_mutation_family"] = {}
    for source, rows in attacks.groupby("source"):
        out["by_mutation_family"][source.split(":")[1]] = rates(rows)
    with open(os.path.join("results", "novelty.json"), "w") as f:
        json.dump(out, f, indent=2)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    assert nearest_similarity(["union select 1"], ["union select 1", "zzz"])[0] == 1.0
    main()
