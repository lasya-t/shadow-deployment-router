"""The serving API. Production answers every request; the candidate sees the same input in the shadow.

modes
  none          production only
  inline        the candidate is awaited inside the request (the naive way)
  shadow        the candidate runs as a detached task after the answer is ready; failures are logged, not raised
  canary        a share of requests is *answered* by the candidate
"""
from __future__ import annotations

import asyncio
import random
import time

from fastapi import FastAPI

THRESHOLD = 0.5  # offer a retention discount above this score


class ShadowLog:
    def __init__(self):
        self.rows: list[dict] = []
        self.dropped = 0


def create_app(prod, cand, mode: str = "shadow", sample: float = 1.0, canary_share: float = 0.05,
               max_in_flight: int = 200, seed: int = 0) -> tuple[FastAPI, ShadowLog]:
    app = FastAPI()
    log = ShadowLog()

    def draw(f: dict) -> float:
        """Per-request random number keyed on the customer: the same customer is always in or out of the
        canary or the shadow sample, and runs are repeatable."""
        return random.Random(f"{seed}-{f['customer_id']}").random()
    in_flight: set[asyncio.Task] = set()
    sem = asyncio.Semaphore(max_in_flight)

    async def run_shadow(f: dict, prod_score: float):
        if sem.locked():  # shadow traffic must never queue up behind itself
            log.dropped += 1
            return
        async with sem:
            t = time.perf_counter()
            try:
                s, err = await cand.predict(f), None
            except Exception as e:  # noqa: BLE001 - a shadow failure is data, never an outage
                s, err = None, type(e).__name__
            log.rows.append({"customer_id": f["customer_id"], "plan": f["plan"], "prod": prod_score, "cand": s,
                             "cand_ms": (time.perf_counter() - t) * 1000, "error": err})

    @app.post("/score")
    async def score(f: dict):
        if mode == "canary" and draw(f) < canary_share:
            s = await cand.predict(f)  # a canary failure reaches the user
            return {"score": s, "offer": s > THRESHOLD, "model": cand.name}
        s = await prod.predict(f)
        if mode == "inline" and draw(f) < sample:
            c = await cand.predict(f)
            log.rows.append({"customer_id": f["customer_id"], "plan": f["plan"], "prod": s, "cand": c,
                             "cand_ms": None, "error": None})
        elif mode == "shadow" and draw(f) < sample:
            task = asyncio.create_task(run_shadow(f, s))
            in_flight.add(task)
            task.add_done_callback(in_flight.discard)
        return {"score": s, "offer": s > THRESHOLD, "model": prod.name}

    app.state.in_flight = in_flight
    return app, log
