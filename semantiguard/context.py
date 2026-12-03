"""The paper's 12 session / HTTP context features.

`ContextTracker` computes them from real requests (the proxy uses it). For evaluation there are no real
sessions, so `simulate` invents them INDEPENDENTLY OF THE LABEL: they carry no information about attacks
beyond what is computed from the query text itself, and any result using them must say "simulated context".
"""
import math
import re
from collections import Counter

import numpy as np

NAMES = ("session_age", "query_rate", "endpoint_consistency", "agent_anomaly", "length_vs_endpoint",
         "time_of_day", "geo_risk", "authenticated", "param_entropy", "verb_consistency", "prior_violation",
         "size_z")
TOOL_AGENT = re.compile(r"sqlmap|curl|wget|python|nikto|havij|^$", re.IGNORECASE)


def entropy(text):
    counts = Counter(text)
    return -sum(n / len(text) * math.log2(n / len(text)) for n in counts.values()) if text else 0.0


class ContextTracker:
    def __init__(self, length_stats=None, transitions=None, sessions=None):
        """length_stats: {endpoint: (mean, std)}; sessions: any dict-like store (Redis wrapper in the proxy)."""
        self.length_stats = length_stats or {}
        self.transitions = transitions if transitions is not None else {}
        self.sessions = sessions if sessions is not None else {}

    def features(self, request):
        """request: session, time (epoch s, UTC), endpoint, agent, query, authenticated, params, verb, size."""
        key, now, endpoint = request["session"], request["time"], request["endpoint"]
        state = self.sessions.get(key) or {"start": now, "recent": [], "last": None, "agent": request["agent"],
                                           "verbs": {}, "violations": 0, "sizes": []}
        recent = [t for t in state["recent"] if now - t <= 60] + [now]
        row = self.transitions.get(state["last"], {})
        consistency = (row.get(endpoint, 0) + 1) / (sum(row.values()) + max(len(self.length_stats), 1))
        verbs = state["verbs"].get(endpoint, {})
        mean, std = self.length_stats.get(endpoint, (len(request["query"]), 1.0))
        sizes = state["sizes"]
        size_z = (request["size"] - np.mean(sizes)) / (np.std(sizes) + 1.0) if sizes else 0.0
        out = [
            math.log1p(now - state["start"]),
            len(recent) / 60.0,
            consistency,
            float(request["agent"] != state["agent"] or bool(TOOL_AGENT.search(request["agent"]))),
            (len(request["query"]) - mean) / max(std, 1.0),
            (now % 86400) / 86400.0,
            0.0,  # geolocation risk: neutral until a real IP-intelligence feed is connected
            float(request["authenticated"]),
            entropy("".join(request["params"])),
            verbs.get(request["verb"], 0) / sum(verbs.values()) if verbs else 1.0,
            float(state["violations"] > 0),
            float(size_z),
        ]
        verbs = {**verbs, request["verb"]: verbs.get(request["verb"], 0) + 1}
        self.sessions[key] = {**state, "recent": recent, "last": endpoint, "sizes": (sizes + [request["size"]])[-50:],
                              "verbs": {**state["verbs"], endpoint: verbs}}
        return out

    def record_violation(self, key):
        state = self.sessions.get(key)
        if state:
            self.sessions[key] = {**state, "violations": state["violations"] + 1}


AGENTS = ("Mozilla/5.0 (Windows NT 10.0) Chrome/130", "Mozilla/5.0 (Macintosh) Safari/17",
          "Mozilla/5.0 (X11; Linux) Firefox/131", "python-requests/2.32", "curl/8.4")
PARAMS = ("id", "q", "name", "page", "sort", "email", "token", "filter", "date", "type")


def simulate(queries, endpoints, length_stats, seed=0):
    """Feature matrix (n x 12) for rows given made-up sessions. Nothing here looks at labels."""
    rng = np.random.default_rng(seed)
    tracker = ContextTracker(length_stats)
    order = rng.permutation(len(queries))
    out = np.zeros((len(queries), len(NAMES)), dtype=np.float32)
    session, left, now = 0, 0, 0.0
    for i in order:
        if left == 0:
            session += 1
            left = int(rng.integers(1, 30))
            now = float(rng.uniform(1.75e9, 1.76e9))
            agent = AGENTS[rng.choice(5, p=[0.45, 0.25, 0.27, 0.02, 0.01])]
            authenticated = bool(rng.random() < 0.7)
            violated = rng.random() < 0.03
        left -= 1
        now += float(rng.exponential(20))
        key = str(session)
        out[i] = tracker.features({
            "session": key, "time": now, "endpoint": endpoints[i], "agent": agent, "query": queries[i],
            "authenticated": authenticated, "params": list(rng.choice(PARAMS, size=int(rng.integers(1, 4)))),
            "verb": "GET" if rng.random() < 0.8 else "POST", "size": len(queries[i]) + int(rng.integers(200, 900)),
        })
        if violated:
            tracker.record_violation(key)
    return out
