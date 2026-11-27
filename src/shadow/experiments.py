from __future__ import annotations

import asyncio

import pandas as pd

from shadow.load import run
from shadow.models import candidate, candidate_fixed, production, requests
from shadow.report import compare, gate
from shadow.router import THRESHOLD, create_app

N = 2_000


def modes() -> pd.DataFrame:
    """What the user sees in each mode."""
    async def go():
        rows = []
        for mode in ("none", "inline", "shadow", "canary"):
            app, log = create_app(production(), candidate(), mode)
            r = await run(app, requests(N))
            r.pop("answers")
            rows.append({"mode": mode, **r, "candidate_calls_logged": len(log.rows)})
        return rows
    return pd.DataFrame(asyncio.run(go()))


def shadow_report(model_factory=candidate, sample: float = 1.0, n: int = N, seed: int = 0):
    async def go():
        app, log = create_app(production(), model_factory(), "shadow", sample=sample, seed=seed)
        await run(app, requests(n, seed=seed), rate_per_s=1_000)
        return log
    log = asyncio.run(go())
    seg, summary = compare(log.rows)
    return seg, summary, gate(seg, summary), gate(seg, summary, per_segment=False)


def sampling(prepaid_shift: float = 0.11) -> pd.DataFrame:
    """A subtler regression (prepaid scores +0.11). Shadowing a sample of traffic is cheaper, but the prepaid
    segment then has too few rows for its interval to clear the bar."""
    rows = []
    for n in (2_000, 10_000):
        for sample in (1.0, 0.2, 0.05):
            seg, summary, fails, _ = shadow_report(lambda: candidate(prepaid_shift=prepaid_shift), sample, n)
            pre = seg.set_index("plan").loc["prepaid"]
            rows.append({"requests": n, "shadow_sample": sample, "prepaid_rows": int(pre.n),
                         "prepaid_agreement": pre.decision_agreement,
                         "prepaid_95ci": f"{pre.ci_low:.1%} - {pre.ci_high:.1%}",
                         "overall_agreement": summary["decision_agreement"],
                         "prepaid_blocked": any(f.startswith("prepaid") for f in fails)})
    return pd.DataFrame(rows)


def canary_damage() -> dict:
    """Under a 5% canary, real customers are answered by the candidate. Who got an error, and who got a
    different offer than production would have made?"""
    async def go():
        app, _ = create_app(production(), candidate(), "canary", canary_share=0.05, seed=4)
        reqs = requests(N, seed=4)
        r = await run(app, reqs)
        prod = production()
        by_id = {f["customer_id"]: f for f in reqs}
        canary = [a for a in r["answers"] if a["model"] != prod.name]
        changed = 0
        for a in canary:
            if a["model"] == "error":
                continue
            would = await prod.predict(by_id[a["customer_id"]])
            changed += (would > THRESHOLD) != a["offer"]
        return {"requests": N, "answered_by_candidate": len(canary),
                "errors_shown_to_customers": sum(a["model"] == "error" for a in canary),
                "offers_different_from_production": changed}
    return asyncio.run(go())
