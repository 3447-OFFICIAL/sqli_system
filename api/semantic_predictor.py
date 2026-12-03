"""Adapts SQL-SemantiGuard to the response the API and dashboard already use.

Used when a trained detector exists in data/models/semantiguard (python -m semantiguard.evaluate writes it);
otherwise the API keeps the older ensemble.
"""
import os
import time

import numpy as np

from semantiguard.context import ContextTracker
from semantiguard.detector import Detector
from semantiguard.evaluate import MODEL_DIR


def available(folder=MODEL_DIR):
    return os.path.exists(os.path.join(folder, "rest.joblib"))


class SemanticPredictor:
    def __init__(self, folder=MODEL_DIR):
        self.detector = Detector.load(folder)
        self.tracker = ContextTracker(self.detector.length_stats)

    def predict(self, query, session="unknown", endpoint="unknown", agent="Mozilla", authenticated=True):
        name = endpoint if endpoint in self.detector.profiles.by_name else "unknown"
        features = np.array(self.tracker.features({
            "session": session, "time": time.time(), "endpoint": name, "agent": agent, "query": query,
            "authenticated": authenticated, "params": ["query"], "verb": "POST", "size": len(query)}),
            dtype=np.float32)
        out = self.detector.explain(query, name, features)
        p, intents = out["probability"], out["intents"]
        attack = p > 0.5
        if attack:
            self.tracker.record_violation(session)
        return {
            "prediction": int(attack),
            "confidence": p if attack else 1 - p,
            "risk_level": "High" if p > 0.8 else "Medium" if attack else "Low",
            "individual_probabilities": {"SQL-BERT": out["sqlbert"], "LightGBM": out["lightgbm"],
                                         "IntentMismatch": out["intent_mismatch"]},
            "attack_type": max(intents, key=intents.get).replace("_", " ").title() if attack else "Normal",
            "keywords": [],
            "consensus_data": {
                "semantic": 100 * out["sqlbert"], "time": 100 * intents["time_delay"],
                "union": 100 * intents["union_injection"], "boolean": 100 * intents["boolean_blind"],
                "tautology": 100 * intents["auth_bypass"], "obf": min(100.0, 300 * out["comment_ratio"]),
            },
        }
