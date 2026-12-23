"""Evaluate SkeletonAllowList in front of the frozen SQL-SemantiGuard model on captured live traffic.

Usage:
    python -m semantiguard.eval_allowlist

Writes results/allowlist_eval.json. For each app (WordPress, Redmine), the allow-list is fit on 80% of
distinct legitimate statements (holding out 20% of distinct benign statements to test new literal values
on an onboarded app). All real SQLMap attacks and executed AI-written attacks are tested for bypasses.
"""
import hashlib
import json
import os

import numpy as np
import pandas as pd

from . import capture
from .skeleton import SkeletonAllowList


def _is_test_benign(query: str) -> bool:
    return int(hashlib.sha256(f"allowtest:{query}".encode("utf-8", "replace")).hexdigest()[:4], 16) < int(0.2 * 65536)


def evaluate_app(app: str, threshold: float = 0.5) -> dict:
    capture.use(app)
    scores_path = os.path.join(capture.OUT, "scores.csv")
    benign_path = os.path.join(capture.OUT, "benign_all.csv")
    replay_path = os.path.join(capture.OUT, "replay.csv")

    scores = pd.read_csv(scores_path)
    benign_all = pd.read_csv(benign_path)
    replay = pd.read_csv(replay_path)

    # Fit allow-list on 80% of distinct legitimate statements; evaluate on the held-out 20%.
    benign_queries = benign_all["query"].astype(str).tolist()
    fit_queries = [q for q in benign_queries if not _is_test_benign(q)]
    test_mask_scores = scores["query"].astype(str).map(_is_test_benign) & (scores["label"] == 0)

    allowlist = SkeletonAllowList().fit(fit_queries)
    raw_preds = (scores["semantiguard_seed0_frozen"].to_numpy() > threshold)
    allowed = np.array([allowlist.allow(q) for q in scores["query"].astype(str)])
    combined_preds = raw_preds & ~allowed

    benign_eval = test_mask_scores.to_numpy()
    attacks = (scores["label"] == 1).to_numpy()
    replay_queries = replay["query"].astype(str).tolist()
    replay_allowed = sum(allowlist.allow(q) for q in replay_queries)
    sqlmap_allowed = int(allowed[attacks].sum())

    # Show a few example bypasses if any exist so safety gaps can be inspected directly.
    bypasses = [
        q for q, is_att, is_all in zip(scores["query"].astype(str), attacks, allowed)
        if is_att and is_all
    ][:5]
    ai_bypasses = [q for q in replay_queries if allowlist.allow(q)][:5]

    return {
        "app": app,
        "allowlist_shapes": len(allowlist),
        "fit_benign_statements": len(fit_queries),
        "eval_benign_statements": int(benign_eval.sum()),
        "sqlmap_attacks": int(attacks.sum()),
        "ai_written_attacks": len(replay_queries),
        "frozen_model_only": {
            "benign_fpr": float(raw_preds[benign_eval].mean()) if benign_eval.any() else 0.0,
            "sqlmap_detected": float(raw_preds[attacks].mean()) if attacks.any() else 0.0,
        },
        "allowlist_plus_frozen": {
            "benign_fpr": float(combined_preds[benign_eval].mean()) if benign_eval.any() else 0.0,
            "benign_bypass_coverage": float(allowed[benign_eval].mean()) if benign_eval.any() else 0.0,
            "sqlmap_detected": float(combined_preds[attacks].mean()) if attacks.any() else 0.0,
            "sqlmap_allowed_bypasses": sqlmap_allowed,
            "sqlmap_bypass_rate": float(sqlmap_allowed / max(attacks.sum(), 1)),
            "ai_written_allowed_bypasses": int(replay_allowed),
            "ai_written_bypass_rate": float(replay_allowed / max(len(replay_queries), 1)),
        },
        "sample_sqlmap_bypasses": bypasses,
        "sample_ai_bypasses": ai_bypasses,
    }


def main():
    os.makedirs("results", exist_ok=True)
    results = {app: evaluate_app(app) for app in ("wordpress", "redmine")}
    out_path = os.path.join("results", "allowlist_eval.json")
    with open(out_path, "w", encoding="utf-8") as handle:
        json.dump(results, handle, indent=2)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
