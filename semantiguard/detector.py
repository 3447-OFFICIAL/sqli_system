"""SQL-SemantiGuard: 19 AST + 128 SQL-BERT + 1 GMM + 12 context = 160 features -> LightGBM, fused with SQL-BERT."""
import os

import joblib
import lightgbm as lgb
import numpy as np
import torch
from transformers import AutoTokenizer

from . import behaviour, sqlbert
from .ast_features import features as ast_features
from .normalize import normalize

COLUMNS = {"ast": slice(0, 19), "semantic": slice(19, 147), "gmm": slice(147, 148), "context": slice(148, 160)}
PAPER_LGBM_WEIGHT, PAPER_THRESHOLD = 0.45, 0.5


def train_lgbm(x, y, x_val, y_val, seed):
    model = lgb.LGBMClassifier(num_leaves=63, learning_rate=0.05, min_child_samples=20, reg_alpha=0.1,
                               reg_lambda=0.1, n_estimators=1000, random_state=seed, verbose=-1)
    model.fit(x, y, eval_set=[(x_val, y_val)], callbacks=[lgb.early_stopping(50, verbose=False)])
    return model


def _design_matrix(model, tokenizer, profiles, queries, endpoints, context):
    """(160-column matrix, probs n x 23, P_bert, mismatch, endpoint specificity)"""
    probs, embeddings = sqlbert.encode(model, tokenizer, [normalize(q) for q in queries])
    surprise, mismatch, sharpness = profiles.score(embeddings, probs, endpoints)
    x = np.hstack([np.array([ast_features(q) for q in queries]), embeddings, surprise[:, None], context])
    assert x.shape[1] == 160
    return x.astype(np.float32), probs, probs[:, sqlbert.ADVERSARIAL].sum(1), mismatch, sharpness


def design_matrix(model, tokenizer, profiles, queries, endpoints, context):
    """(160-column matrix, P_bert, mismatch, endpoint specificity)"""
    x, _, p_bert, mismatch, sharpness = _design_matrix(model, tokenizer, profiles, queries, endpoints, context)
    return x, p_bert, mismatch, sharpness


def fuse(p_lgbm, p_bert, mismatch, sharpness, lgbm_weight, alpha):
    mixed = lgbm_weight * p_lgbm + (1 - lgbm_weight) * p_bert
    return behaviour.adaptive_fusion(mixed, mismatch, sharpness, alpha)


class Detector:
    def __init__(self, model, tokenizer, profiles, lgbm, length_stats, alpha):
        self.model, self.tokenizer, self.profiles, self.lgbm = model, tokenizer, profiles, lgbm
        self.length_stats, self.alpha = length_stats, alpha

    def windows(self, query):
        """How many SQL-BERT windows scoring `query` takes: the cost a caller can refuse before paying it."""
        ids = self.tokenizer(normalize(query), add_special_tokens=False)["input_ids"]
        return len(sqlbert._window_chunks(ids))

    def score(self, queries, endpoints, context):
        """Attack probability per query, with the paper's 0.45 / 0.55 weights."""
        x, p_bert, mismatch, sharpness = design_matrix(self.model, self.tokenizer, self.profiles, queries,
                                                       endpoints, context)
        p_lgbm = self.lgbm.predict_proba(x)[:, 1]
        return fuse(p_lgbm, p_bert, mismatch, sharpness, PAPER_LGBM_WEIGHT, self.alpha)

    def explain(self, query, endpoint, context):
        """One query: the final probability and the parts behind it (single encoder pass)."""
        x, probs, p_bert, mismatch, sharpness = _design_matrix(
            self.model, self.tokenizer, self.profiles, [query], [endpoint], context[None, :]
        )
        p_lgbm = self.lgbm.predict_proba(x)[:, 1]
        p = fuse(p_lgbm, p_bert, mismatch, sharpness, PAPER_LGBM_WEIGHT, self.alpha)
        return {"probability": float(p[0]), "lightgbm": float(p_lgbm[0]), "sqlbert": float(p_bert[0]),
                "intent_mismatch": float(mismatch[0]), "intents": dict(zip(sqlbert.INTENTS, probs[0].tolist())),
                "comment_ratio": float(x[0, 18])}

    def save(self, folder):
        os.makedirs(folder, exist_ok=True)
        self.model.encoder.save_pretrained(os.path.join(folder, "encoder"))
        self.tokenizer.save_pretrained(os.path.join(folder, "encoder"))
        torch.save({"project": self.model.project.state_dict(), "head": self.model.head.state_dict()},
                   os.path.join(folder, "heads.pt"))
        joblib.dump({"profiles": self.profiles, "lgbm": self.lgbm, "length_stats": self.length_stats,
                     "alpha": self.alpha}, os.path.join(folder, "rest.joblib"))

    @classmethod
    def load(cls, folder, device=sqlbert.DEVICE):
        """Only load folders written by save(): joblib files can execute code."""
        encoder = os.path.join(folder, "encoder")
        model = sqlbert.IntentModel(encoder)
        heads = torch.load(os.path.join(folder, "heads.pt"), map_location="cpu", weights_only=True)
        model.project.load_state_dict(heads["project"])
        model.head.load_state_dict(heads["head"])
        rest = joblib.load(os.path.join(folder, "rest.joblib"))
        return cls(model.to(device).eval(), AutoTokenizer.from_pretrained(encoder), rest["profiles"], rest["lgbm"],
                   rest["length_stats"], rest["alpha"])
