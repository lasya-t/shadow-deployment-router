"""Compare production and candidate from the shadow log, and decide whether the candidate may be promoted."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from shadow.router import THRESHOLD

GATE = {"min_agreement": 0.95, "max_error_rate": 0.01, "max_p99_ms": 50.0}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


def compare(rows: list[dict]) -> tuple[pd.DataFrame, dict]:
    df = pd.DataFrame(rows)
    ok = df[df.error.isna()]
    agree = (ok["prod"] > THRESHOLD) == (ok["cand"] > THRESHOLD)
    seg = []
    for plan, g in ok.assign(agree=agree).groupby("plan"):
        lo, hi = wilson(int(g.agree.sum()), len(g))
        seg.append({"plan": plan, "n": len(g), "decision_agreement": round(g.agree.mean(), 3),
                    "ci_low": round(lo, 3), "ci_high": round(hi, 3),
                    "mean_score_shift": round(float((g.cand - g["prod"]).mean()), 3),
                    "offers_prod": int((g["prod"] > THRESHOLD).sum()), "offers_cand": int((g.cand > THRESHOLD).sum())})
    seg = pd.DataFrame(seg)
    lat = df.cand_ms.dropna()
    summary = {"shadowed": len(df), "candidate_errors": int(df.error.notna().sum()),
               "error_rate": round(float(df.error.notna().mean()), 4), "decision_agreement": round(float(agree.mean()), 4),
               "cand_p50_ms": round(float(np.percentile(lat, 50)), 1) if len(lat) else None,
               "cand_p99_ms": round(float(np.percentile(lat, 99)), 1) if len(lat) else None}
    return seg, summary


def gate(seg: pd.DataFrame, summary: dict, per_segment: bool = True) -> list[str]:
    """Reasons to block promotion; empty means go. A segment fails only if its whole 95% interval is below the
    bar, so a small segment isn't failed on noise alone."""
    fails = []
    if summary["decision_agreement"] < GATE["min_agreement"]:
        fails.append(f"overall agreement {summary['decision_agreement']:.1%} < {GATE['min_agreement']:.0%}")
    if summary["error_rate"] > GATE["max_error_rate"]:
        fails.append(f"error rate {summary['error_rate']:.1%} > {GATE['max_error_rate']:.0%}")
    if summary["cand_p99_ms"] is not None and summary["cand_p99_ms"] > GATE["max_p99_ms"]:
        fails.append(f"p99 {summary['cand_p99_ms']:.0f} ms > {GATE['max_p99_ms']:.0f} ms")
    if per_segment:
        for r in seg.itertuples():
            if r.ci_high < GATE["min_agreement"]:
                fails.append(f"{r.plan}: agreement {r.decision_agreement:.1%} (95% CI up to {r.ci_high:.1%})")
    return fails
