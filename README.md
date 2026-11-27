# shadow-deployment-router

Testing a new model on live traffic without letting it affect anyone. A FastAPI scoring service answers
every request with the production model and sends the same input to the candidate in the shadow. A report then
compares the two and decides whether the candidate may be promoted.

The service scores churn risk, and a score above 0.5 triggers a retention offer. Two candidates:

- **cand-v2** is a bit more accurate on postpaid customers, but it was trained without prepaid customers'
  top-up data, so it scores prepaid customers about 0.17 higher and changes their offers. It's also slower
  (p50 ~26 ms against production's ~9 ms) and fails 5% of calls.
- **cand-v3** is the fixed version.

## Modes

| mode | what happens |
|---|---|
| `none` | production only |
| `inline` | the candidate is awaited inside the request (the naive way) |
| `shadow` | the candidate runs as a detached `asyncio` task once the answer is ready; failures are logged, never raised; if too many shadow calls are in flight, new ones are dropped rather than queued |
| `canary` | a share of requests is *answered* by the candidate |

Who gets shadowed or canaried is decided by a hash of the customer ID, so the same customer is always in or
out, and every run repeats exactly.

## Results

`python -m shadow` (with `PYTHONPATH=src`). 2,000 requests at 400 per second through the ASGI app.

**What users see**

| mode | user errors | p50 | p99 |
|---|---|---|---|
| production only | 0 | 9.0 ms | 14.0 ms |
| inline candidate | **86** | 34.9 ms | 73.5 ms |
| shadow | 0 | 9.1 ms | 14.1 ms |
| 5% canary | 3 | 9.2 ms | 38.4 ms |

Inline "shadowing" isn't a shadow: users pay the candidate's latency and receive its failures. A detached
task costs them nothing measurable.

**A 5% canary** (different sample): 88 real customers were answered by cand-v2. 4 got an error and 5 got a
different offer than production would have made. Small numbers, but they were real customers. The shadow
learned the same things without touching anyone.

**Shadow comparison of cand-v2**

| plan | rows | decision agreement | 95% CI | mean score shift | offers (prod → cand) |
|---|---|---|---|---|---|
| postpaid | 1,614 | 98.5% | 97.7 – 98.9% | 0.000 | 411 → 416 |
| prepaid | 300 | **84.7%** | 80.2 – 88.3% | **+0.176** | 66 → 112 |

Overall agreement is 96.3%, which passes a 95% bar. Error rate (4.3%) and p99 (59 ms against a 50 ms
budget) fail anyway, but **if those were fixed, a gate on totals alone would promote a model that sends 70%
more retention offers to prepaid customers.** The gate here also checks each segment, and blocks a segment
only when its whole 95% interval is below the bar, so a small segment isn't failed on noise.

**cand-v3** agrees 98.5% overall and 98.4% on prepaid, errors 0.15%, p99 38 ms, and passes every check.

**How much traffic to shadow.** A subtler regression (prepaid scores +0.11):

| requests | shadowed | prepaid rows | prepaid agreement | 95% CI | blocked? |
|---|---|---|---|---|---|
| 2,000 | 100% | 300 | 92.7% | 89.1 – 95.1% | no |
| 2,000 | 20% | 73 | 94.5% | 86.7 – 97.8% | no |
| 10,000 | 100% | 1,443 | 92.4% | 91.0 – 93.7% | **yes** |
| 10,000 | 20% | 299 | 93.0% | 89.5 – 95.4% | no |
| 10,000 | 5% | 71 | 94.4% | 86.4 – 97.8% | no |

The regression is real in every row, but only one has enough prepaid rows for the interval to clear the bar.
Sampling the shadow saves compute, at the price of running it longer before the decision means anything.
The answer is "run it until the smallest segment you care about has enough rows", not "run it for a day".

## Layout

```
src/shadow/models.py       production model and candidates (simulated latency, failures, the prepaid bug)
src/shadow/router.py       FastAPI app with the four modes
src/shadow/load.py         steady-rate load from an async client
src/shadow/report.py       comparison by segment, Wilson intervals, promotion gate
src/shadow/experiments.py  the tables above
tests/                     pytest
```

## Run

```
pip install -r requirements.txt
PYTHONPATH=src python -m shadow
pytest -q
```

## Limits

The models are simulated and the load runs in one process through `httpx.ASGITransport`, not over a network.
In production the shadow log would go to a queue or table instead of a Python list, and a shadow call that
writes anything (a cache, a database) would need to be made read-only first.
