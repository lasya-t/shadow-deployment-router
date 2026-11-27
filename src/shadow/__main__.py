"""python -m shadow"""
import pandas as pd

from shadow import experiments as ex
from shadow.models import candidate, candidate_fixed

pd.set_option("display.width", 220)


def main() -> None:
    print("== what users see (2,000 requests at 400/s)\n" + ex.modes().to_string(index=False))
    print("\n== 5% canary\n", ex.canary_damage())
    for name, factory in (("cand-v2", candidate), ("cand-v3 (fixed)", candidate_fixed)):
        seg, summary, fails, overall_only = ex.shadow_report(factory)
        print(f"\n== shadow comparison: {name}\n{seg.to_string(index=False)}\n{summary}")
        print("gate with segments:", fails or "PASS")
        print("gate on totals only:", overall_only or "PASS")
    print("\n== a subtler regression and how much traffic is shadowed\n" + ex.sampling().to_string(index=False))


if __name__ == "__main__":
    main()
