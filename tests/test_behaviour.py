"""Run: python -m unittest tests.test_behaviour"""
import unittest

import numpy as np

from semantiguard import behaviour, context
from semantiguard.sqlbert import INTENTS


class Behaviour(unittest.TestCase):
    def test_jsd_bounds(self):
        self.assertAlmostEqual(behaviour.jsd([1, 0], [1, 0])[0], 0, places=6)
        self.assertAlmostEqual(behaviour.jsd([1, 0], [0, 1])[0], 1, places=6)

    def test_narrow_endpoint_is_more_specific(self):
        self.assertGreater(behaviour.specificity(np.array([0.97, 0.01, 0.01, 0.01])),
                           behaviour.specificity(np.ones(4) / 4))

    def test_endpoints_do_not_reveal_the_label(self):
        rng = np.random.default_rng(0)
        labels = np.array([0, 1] * 20000)
        intents = np.where(labels == 1, INTENTS.index("union_injection"),
                           rng.integers(0, 9, size=len(labels)))
        names = behaviour.assign_endpoints(intents, labels, rng)
        for name in behaviour.NAMES:
            self.assertAlmostEqual(np.mean(names[labels == 0] == name), np.mean(names[labels == 1] == name), delta=0.01)

    def test_profiles_flag_out_of_profile_traffic_and_fall_back_when_cold(self):
        rng = np.random.default_rng(0)
        z = rng.normal(0, 0.1, size=(700, 4))
        probs = np.tile([0.97, 0.01, 0.01, 0.01], (700, 1))
        names = np.array(["lookup"] * 600 + ["jobs"] * 100)
        profiles = behaviour.Profiles().fit(z, probs, names)
        self.assertIn("jobs", profiles.cold)
        surprise, divergence, sharpness = profiles.score(
            np.array([[0.0] * 4, [3.0] * 4]), np.array([probs[0], [0.01, 0.01, 0.01, 0.97]]), ["lookup", "lookup"])
        self.assertGreater(surprise[1], surprise[0])
        self.assertGreater(divergence[1], divergence[0])


class Context(unittest.TestCase):
    def test_twelve_features_and_violation_memory(self):
        tracker = context.ContextTracker()
        request = {"session": "s", "time": 100.0, "endpoint": "lookup", "agent": "Mozilla", "query": "x",
                   "authenticated": True, "params": ["id"], "verb": "GET", "size": 300}
        first = tracker.features(request)
        tracker.record_violation("s")
        second = tracker.features({**request, "time": 110.0, "agent": "sqlmap/1.8"})
        self.assertEqual(len(first), 12)
        flags = [context.NAMES.index(n) for n in ("prior_violation", "agent_anomaly")]
        self.assertEqual([first[i] for i in flags], [0.0, 0.0])
        self.assertEqual([second[i] for i in flags], [1.0, 1.0])


if __name__ == "__main__":
    unittest.main()
