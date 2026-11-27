"""Send requests at a steady rate and time each one from the client's side."""
from __future__ import annotations

import asyncio
import time

import httpx
import numpy as np


async def run(app, reqs: list[dict], rate_per_s: float = 400) -> dict:
    lat, errors, answers = [], 0, []

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                                 base_url="http://router") as c:
        async def one(f, delay):
            nonlocal errors
            await asyncio.sleep(delay)
            t = time.perf_counter()
            r = await c.post("/score", json=f)
            lat.append((time.perf_counter() - t) * 1000)
            if r.status_code >= 500:
                errors += 1
                answers.append({"customer_id": f["customer_id"], "model": "error"})
            else:
                answers.append({"customer_id": f["customer_id"], **r.json()})

        await asyncio.gather(*[one(f, i / rate_per_s) for i, f in enumerate(reqs)])
    # let detached shadow calls finish before anyone reads the log
    pending = list(app.state.in_flight)
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)
    a = np.array(lat)
    return {"requests": len(reqs), "user_errors": errors, "p50_ms": round(float(np.percentile(a, 50)), 1),
            "p99_ms": round(float(np.percentile(a, 99)), 1), "answers": answers}
