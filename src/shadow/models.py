"""Two churn-risk models: the one in production and a candidate.

The candidate is a little better overall, but it was trained without prepaid customers' recent top-up data,
so for prepaid customers its scores drift up and its decisions change. It is also slower and sometimes fails.
"""
from __future__ import annotations

import asyncio
import math
import random


def _base(f: dict) -> float:
    z = -1.2 + 0.9 * f["support_calls"] - 0.04 * f["tenure_months"] + 0.015 * (f["monthly_bill"] - 60)
    return 1 / (1 + math.exp(-z))


class Model:
    def __init__(self, name: str, latency_ms: float, jitter_ms: float, fail_rate: float = 0.0,
                 prepaid_shift: float = 0.0, noise: float = 0.0):
        self.name, self.latency_ms, self.jitter_ms = name, latency_ms, jitter_ms
        self.fail_rate, self.prepaid_shift, self.noise = fail_rate, prepaid_shift, noise

    async def predict(self, f: dict) -> float:
        # randomness keyed on the customer, so results don't depend on the order concurrent requests run in
        r = random.Random(f"{self.name}-{f['customer_id']}")
        await asyncio.sleep(max(0.0, r.gauss(self.latency_ms, self.jitter_ms)) / 1000)
        if r.random() < self.fail_rate:
            raise RuntimeError(f"{self.name} failed")
        s = _base(f) + r.gauss(0, self.noise)
        if f["plan"] == "prepaid":
            s += self.prepaid_shift
        return min(max(s, 0.0), 1.0)


def production() -> Model:
    return Model("prod-v1", latency_ms=8, jitter_ms=2, noise=0.03)


def candidate(prepaid_shift: float = 0.18, fail_rate: float = 0.05) -> Model:
    return Model("cand-v2", latency_ms=25, jitter_ms=15, fail_rate=fail_rate, prepaid_shift=prepaid_shift,
                 noise=0.02)


def candidate_fixed() -> Model:
    """The candidate retrained with prepaid top-up data, a timeout fix and a smaller feature lookup."""
    return Model("cand-v3", latency_ms=18, jitter_ms=6, fail_rate=0.002, noise=0.02)


def requests(n: int, seed: int = 0) -> list[dict]:
    rng = random.Random(seed)
    return [{"customer_id": i, "plan": "prepaid" if rng.random() < 0.15 else "postpaid",
             "support_calls": rng.choice([0, 0, 0, 1, 1, 2, 3, 4]), "tenure_months": rng.randint(1, 72),
             "monthly_bill": round(rng.uniform(20, 140), 2)} for i in range(n)]
