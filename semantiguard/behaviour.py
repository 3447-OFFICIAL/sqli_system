"""Endpoint behaviour: simulated endpoints, GMM profiles (BIC) and intent mismatch (Jensen-Shannon).

There is no real application traffic in this project, so endpoints are SIMULATED. Benign queries go to an
endpoint that issues their kind of statement (with some noise); attacks are sent to endpoints drawn from the
same overall distribution, so the endpoint alone says nothing about the label.
"""
import numpy as np
from sklearn.mixture import GaussianMixture

from .sqlbert import INTENTS

ENDPOINTS = {
    "lookup": ("simple_select", "filtered_select"),
    "search": ("filtered_select", "join_select"),
    "reports": ("aggregate_select", "nested_select"),
    "catalogue": ("join_select", "aggregate_select", "simple_select"),
    "create": ("insert",),
    "edit": ("update", "delete"),
    "admin": ("create", "alter", "drop"),
    "jobs": ("procedure_call", "transaction_or_permission"),
    "form": ("plain_value",),
}
NAMES = tuple(ENDPOINTS)
MIN_SAMPLES = 500
BENIGN_NOISE = 0.05


def assign_endpoints(intents, labels, rng):
    """intents: weak intent index per row; labels: 0/1. Returns an endpoint name per row."""
    intents, labels = np.asarray(intents), np.asarray(labels)
    out = np.empty(len(labels), dtype=object)
    for i in np.flatnonzero(labels == 0):
        fits = [e for e, kinds in ENDPOINTS.items() if INTENTS[intents[i]] in kinds]
        out[i] = rng.choice(fits if fits and rng.random() > BENIGN_NOISE else NAMES)
    benign = out[labels == 0]
    out[labels == 1] = rng.choice(benign, size=int((labels == 1).sum()))
    return out.astype(str)


def jsd(p, q):
    """Jensen-Shannon divergence in bits (0 = same, 1 = disjoint), row-wise."""
    p, q = np.atleast_2d(p) + 1e-12, np.atleast_2d(q) + 1e-12
    p, q = p / p.sum(1, keepdims=True), q / q.sum(1, keepdims=True)
    m = (p + q) / 2
    return 0.5 * ((p * np.log2(p / m)).sum(1) + (q * np.log2(q / m)).sum(1))


def specificity(q):
    """1 for an endpoint that always shows one intent, 0 for one that shows all of them evenly."""
    q = q / q.sum()
    return float(1 + (q * np.log(q + 1e-12)).sum() / np.log(len(q)))


def fit_gmm(embeddings, seed=0, max_components=8):
    """Component count picked by BIC. ponytail: diagonal covariance, full needs far more than 500 samples in 128-d."""
    best = None
    for k in range(1, max_components + 1):
        model = GaussianMixture(k, covariance_type="diag", reg_covar=1e-4, random_state=seed).fit(embeddings)
        bic = model.bic(embeddings)
        if best is None or bic < best[0]:
            best = (bic, model)
    return best[1]


class Profiles:
    """Fitted on benign traffic only. Endpoints with fewer than MIN_SAMPLES use the all-traffic profile."""

    def fit(self, embeddings, probs, endpoints, seed=0):
        shared = (fit_gmm(embeddings, seed), probs.mean(0))
        self.by_name, self.cold = {}, []
        for name in NAMES:
            rows = np.asarray(endpoints) == name
            if rows.sum() >= MIN_SAMPLES:
                self.by_name[name] = (fit_gmm(embeddings[rows], seed), probs[rows].mean(0))
            else:
                self.by_name[name] = shared
                self.cold.append(name)
        self.by_name["unknown"] = shared  # traffic that names no endpoint
        self.cold.append("unknown")
        return self

    def score(self, embeddings, probs, endpoints):
        """(-log P(z), JSD from the endpoint's intent mix, endpoint specificity) per row."""
        endpoints = np.asarray(endpoints)
        surprise, divergence, sharpness = (np.zeros(len(endpoints)) for _ in range(3))
        for name in self.by_name:
            rows = endpoints == name
            if rows.any():
                gmm, mix = self.by_name[name]
                surprise[rows] = np.clip(-gmm.score_samples(embeddings[rows]), -1e4, 1e4)
                divergence[rows] = jsd(probs[rows], mix)
                sharpness[rows] = 0.0 if name in self.cold else specificity(mix)
        return surprise, divergence, sharpness


def adaptive_fusion(p, divergence, sharpness, alpha):
    """Blend in the mismatch more strongly where the endpoint's contract is narrow."""
    weight = alpha * sharpness
    return (1 - weight) * p + weight * divergence
