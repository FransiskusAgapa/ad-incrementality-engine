"""
Day 1, Step 8: the baseline number.

Question this answers:
    "On average, how much does the ad raise the chance of a conversion (and a visit),
     and could a gap this size be luck?"

The number is called the ATE: Average Treatment Effect.
    ATE = (rate in the ad group) - (rate in the holdout group)

Because users were ASSIGNED to groups by a fair coin flip (Step 6 confirmed it),
this difference is the effect of being assigned to the ad group.

It is computed twice, on purpose:
    - on the 10% build sample
    - on the full build set
so you can see how more data makes the confidence interval narrower.

The REPLAY set is not touched.

Run from the project root:
    python scripts/04_baseline_ate.py
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
DATASETS = {
    "build_10pct": PROCESSED_DIR / "build_10pct.parquet",
    "build_full": PROCESSED_DIR / "build_full.parquet",
}
OUT_JSON = PROJECT_ROOT / "reports" / "03_baseline_ate.json"

GROUP_COL = "treatment"
OUTCOME_COLS = ["conversion", "visit"]
CONFIDENCE = 0.95

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("baseline_ate")


def ate_for(df: pd.DataFrame, outcome: str) -> dict:
    """ATE for one outcome, with a confidence interval. All rates are returned in percent."""
    ad = df.loc[df[GROUP_COL] == 1, outcome]
    holdout = df.loc[df[GROUP_COL] == 0, outcome]

    n_ad, n_holdout = len(ad), len(holdout)
    rate_ad, rate_holdout = float(ad.mean()), float(holdout.mean())

    ate = rate_ad - rate_holdout

    # Standard error: how much this gap would wobble if we re-ran the experiment with new users.
    standard_error = np.sqrt(rate_ad * (1 - rate_ad) / n_ad + rate_holdout * (1 - rate_holdout) / n_holdout)

    # For 95% confidence the multiplier is about 1.96.
    multiplier = stats.norm.ppf(1 - (1 - CONFIDENCE) / 2)
    low, high = ate - multiplier * standard_error, ate + multiplier * standard_error

    z_score = ate / standard_error
    p_value = float(2 * stats.norm.sf(abs(z_score)))

    return {
        "outcome": outcome,
        "n_ad_group": n_ad,
        "n_holdout": n_holdout,
        "rate_ad_group_pct": round(100 * rate_ad, 4),
        "rate_holdout_pct": round(100 * rate_holdout, 4),
        "ate_points": round(100 * ate, 4),
        "ci_low_points": round(100 * low, 4),
        "ci_high_points": round(100 * high, 4),
        "ci_width_points": round(100 * (high - low), 4),
        "relative_lift_pct": round(100 * ate / rate_holdout, 2),
        "z_score": round(float(z_score), 1),
        "p_value": p_value,
        "interval_excludes_zero": bool(low > 0 or high < 0),
    }


def main() -> None:
    results = {}
    for name, path in DATASETS.items():
        log.info("Loading %s (only the 3 columns needed)", path.name)
        df = pd.read_parquet(path, columns=[GROUP_COL] + OUTCOME_COLS)
        results[name] = [ate_for(df, outcome) for outcome in OUTCOME_COLS]

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps({
        "computed_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "confidence": CONFIDENCE,
        "note": "ATE of being ASSIGNED to the ad group (treatment column). Replay set not used.",
        "results": results,
    }, indent=2))

    print("\n================ BASELINE: AVERAGE TREATMENT EFFECT ================")
    print(f"Confidence level: {CONFIDENCE:.0%}.  'points' = percentage points.\n")
    for name, rows in results.items():
        print(f"--- {name}  (ad group {rows[0]['n_ad_group']:,} | holdout {rows[0]['n_holdout']:,}) ---")
        for r in rows:
            print(f"  {r['outcome']:<10}  holdout {r['rate_holdout_pct']:.4f}%  ->  ad group {r['rate_ad_group_pct']:.4f}%")
            print(f"              ATE = {r['ate_points']:+.4f} points   "
                  f"95% CI [{r['ci_low_points']:.4f}, {r['ci_high_points']:.4f}]   width {r['ci_width_points']:.4f}")
            print(f"              relative lift {r['relative_lift_pct']:+.1f}%   z = {r['z_score']}   "
                  f"interval excludes zero: {'YES' if r['interval_excludes_zero'] else 'NO'}")
        print()

    small = results["build_10pct"][0]["ci_width_points"]
    large = results["build_full"][0]["ci_width_points"]
    print(f"Conversion interval width: {small:.4f} points on the 10% sample vs {large:.4f} on the full build set")
    print(f"That is {small / large:.1f}x narrower with 10x the data.")
    print(f"\nSaved to: {OUT_JSON}")
    print("====================================================================\n")


if __name__ == "__main__":
    main()
