"""Adapts SQL-SemantiGuard to the response the API and dashboard use."""
import numpy as np

from semantiguard.detector import Detector
from semantiguard.context import ContextTracker
from semantiguard.manifest import MODEL_DIR, verify
from semantiguard.proxy import context_features


class SemanticPredictor:
    name = "semantiguard"

    def __init__(self, folder=MODEL_DIR):
        self.version = verify(folder)  # before loading: a changed file is never unpickled
        self.detector = Detector.load(folder)
        self.endpoints = sorted(n for n in self.detector.profiles.by_name if n != "unknown")
        self.tracker = ContextTracker(self.detector.length_stats)

    def predict(self, query, endpoint="unknown"):
        """A hand check says what the proxy would say of the statement: no session, no history."""
        name = endpoint if endpoint in self.detector.profiles.by_name else "unknown"
        features = np.array(context_features(self.tracker, {}, query, name), dtype=np.float32)
        out = self.detector.explain(query, name, features)
        p, intents = out["probability"], out["intents"]
        attack = p > 0.5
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
