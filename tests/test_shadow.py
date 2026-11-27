import asyncio

import pandas as pd

from shadow.load import run
from shadow.models import Model, candidate, candidate_fixed, production, requests
from shadow.report import compare, gate, wilson
from shadow.router import create_app


def _run(app, n=300):
    return asyncio.run(run(app, requests(n), rate_per_s=2_000))


def test_shadow_never_changes_the_answer():
    app, log = create_app(production(), candidate(fail_rate=0.5), "shadow")
    r = _run(app)
    assert r["user_errors"] == 0
    assert {a["model"] for a in r["answers"]} == {"prod-v1"}
    assert len(log.rows) == 300 and sum(x["error"] is not None for x in log.rows) > 100


def test_inline_passes_candidate_failures_to_users():
    app, _ = create_app(production(), candidate(fail_rate=0.5), "inline")
    assert _run(app)["user_errors"] > 100


def test_shadow_is_dropped_when_too_many_are_in_flight():
    slow = Model("slow", latency_ms=200, jitter_ms=0)
    app, log = create_app(production(), slow, "shadow", max_in_flight=5)
    _run(app, 100)
    assert log.dropped > 0 and len(log.rows) + log.dropped == 100


def test_gate_blocks_the_prepaid_regression_and_passes_the_fix():
    for factory, should_pass in ((candidate, False), (candidate_fixed, True)):
        app, log = create_app(production(), factory(), "shadow")
        _run(app, 1500)
        seg, summary = compare(log.rows)
        fails = gate(seg, summary)
        assert (fails == []) is should_pass
        if not should_pass:
            assert any(f.startswith("prepaid") for f in fails)


def test_wilson_interval():
    lo, hi = wilson(95, 100)
    assert lo < 0.95 < hi
    assert wilson(0, 0) == (0.0, 1.0)


def test_compare_ignores_failed_rows():
    rows = [{"customer_id": 1, "plan": "prepaid", "prod": 0.6, "cand": 0.7, "cand_ms": 10, "error": None},
            {"customer_id": 2, "plan": "prepaid", "prod": 0.6, "cand": None, "cand_ms": 5, "error": "RuntimeError"}]
    seg, s = compare(rows)
    assert s["candidate_errors"] == 1 and s["decision_agreement"] == 1.0
    assert isinstance(seg, pd.DataFrame) and seg.loc[0, "n"] == 1
