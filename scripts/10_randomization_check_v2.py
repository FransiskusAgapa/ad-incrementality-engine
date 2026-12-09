"""
Day 4, Unit 2: a stricter randomization check.

Why a second version exists:
    The Day 1 check asked "how different are the two groups?" and passed.
    Day 3 then showed the plain comparison overstated the ad's effect.
    The Day 1 question was only half of the right question:

        error in the plain comparison  =  size of the tilt  x  outcome gap of the tilted users

    A small tilt is harmless only when it does NOT sit on the users who drive the outcome.

Two checks, both measured in the outcome's own units (points), not in feature units:

    CHECK 1, prognostic score balance
        Step 1: learn, from HOLDOUT users only, each user's chance of the outcome with NO ad.
                That one number per user is the "prognostic score".
        Step 2: compare the average prognostic score of the ad group with the holdout group.
        If the ad group's average is higher, the ad group would have done better even with
        no ad. That gap is extra credit the plain comparison hands to the ad.

    CHECK 2, plain versus reweighted
        Compute the ad's effect two ways. If the two answers disagree by more than the limit,
        the plain comparison cannot be trusted on its own.

The models are fitted on the training set and measured on the graded (validation) set,
so no user is used to both build and judge a check.

Run from the project root (after 09_reweighted_summary.py):
    python scripts/10_randomization_check_v2.py
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score

from uplift_learners import MODEL_SETTINGS

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
CHANCE_FILE = PROCESSED_DIR / "preds" / "chance_of_ad_group.npy"
OUT_JSON = PROJECT_ROOT / "reports" / "08_randomization_check_v2.json"

FEATURE_COLS = [f"f{i}" for i in range(12)]
OUTCOMES = ["visit", "conversion"]

# Day 1 limits, kept only to show what the old rule would say today.
OLD_AUC_LIMIT = 0.55
OLD_SMD_LIMIT = 0.10

# Day 4 limits: both are shares of the plain effect, so they mean the same thing for any outcome.
EXTRA_CREDIT_LIMIT = 0.10   # CHECK 1 fails if the extra credit is above 10% of the plain effect
SHIFT_LIMIT = 0.10          # CHECK 2 fails if reweighting moves the effect by more than 10%
Z_95 = 1.96                 # multiplier for a 95% interval

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("randomization_check_v2")


def wmean(values: np.ndarray, weights: np.ndarray) -> float:
    return float(np.sum(values * weights) / np.sum(weights))


def effect_points(y: np.ndarray, t: np.ndarray, w: np.ndarray) -> float:
    """Ad group rate minus holdout rate, in points, with each user counted w times."""
    ad, holdout = t == 1, t == 0
    return (wmean(y[ad], w[ad]) - wmean(y[holdout], w[holdout])) * 100


def prognostic_check(train: pd.DataFrame, val: pd.DataFrame, outcome: str, plain_effect: float) -> dict:
    """CHECK 1 for one outcome."""
    holdout_train = train[train["treatment"] == 0]
    log.info("CHECK 1 (%s): learning the no-ad outcome from %s holdout users ...", outcome, f"{len(holdout_train):,}")
    model = HistGradientBoostingClassifier(**MODEL_SETTINGS).fit(holdout_train[FEATURE_COLS], holdout_train[outcome])
    score = model.predict_proba(val[FEATURE_COLS])[:, 1]          # the prognostic score

    t = val["treatment"].to_numpy()
    ad, holdout = score[t == 1], score[t == 0]
    gap = (ad.mean() - holdout.mean()) * 100                       # extra credit, in points
    standard_error = np.sqrt(ad.var(ddof=1) / len(ad) + holdout.var(ddof=1) / len(holdout)) * 100
    low, high = gap - Z_95 * standard_error, gap + Z_95 * standard_error

    pooled_spread = np.sqrt((ad.var(ddof=1) + holdout.var(ddof=1)) / 2)
    smd = float((ad.mean() - holdout.mean()) / pooled_spread) if pooled_spread > 0 else 0.0

    # Does the prognostic score describe real behavior? Compare it with what holdout users actually did.
    actual_holdout_rate = float(val.loc[t == 0, outcome].mean()) * 100

    share = gap / plain_effect if plain_effect != 0 else float("inf")
    failed = bool(low > 0 or high < 0) and abs(share) > EXTRA_CREDIT_LIMIT
    return {
        "outcome": outcome,
        "no_ad_rate_predicted_for_ad_group_pct": round(float(ad.mean()) * 100, 4),
        "no_ad_rate_predicted_for_holdout_pct": round(float(holdout.mean()) * 100, 4),
        "no_ad_rate_actual_for_holdout_pct": round(actual_holdout_rate, 4),
        "extra_credit_points": round(float(gap), 4),
        "ci_low": round(float(low), 4),
        "ci_high": round(float(high), 4),
        "plain_effect_points": round(plain_effect, 4),
        "extra_credit_share_of_effect_pct": round(100 * float(share), 1),
        "smd_of_prognostic_score": round(smd, 4),
        "old_smd_rule_would_say": "PASS" if abs(smd) < OLD_SMD_LIMIT else "FAIL",
        "verdict": "FAIL" if failed else "PASS",
    }


def main() -> None:
    columns = FEATURE_COLS + ["treatment"] + OUTCOMES
    train = pd.read_parquet(PROCESSED_DIR / "train.parquet", columns=columns)
    val = pd.read_parquet(PROCESSED_DIR / "val.parquet", columns=columns)
    t = val["treatment"].to_numpy()
    ones = np.ones(len(val))

    # Each user's estimated chance of being in the ad group (built by script 09, rebuilt here if missing).
    if CHANCE_FILE.exists():
        chance = np.load(CHANCE_FILE).astype(np.float64)
        log.info("Loaded each user's chance of the ad group from %s", CHANCE_FILE.name)
    else:
        log.info("Chance file not found, fitting the guess-the-group model ...")
        guess_group = HistGradientBoostingClassifier(**MODEL_SETTINGS).fit(train[FEATURE_COLS], train["treatment"])
        chance = np.clip(guess_group.predict_proba(val[FEATURE_COLS])[:, 1], 0.50, 0.99)
    if len(chance) != len(val):
        raise SystemExit(f"STOPPED: chance file has {len(chance):,} rows but the graded set has {len(val):,}. Rerun script 09.")
    overall = float(t.mean())
    weights = np.where(t == 1, overall / chance, (1 - overall) / (1 - chance))
    group_auc = float(roc_auc_score(t, chance))

    # ---------------- CHECK 1 and CHECK 2, per outcome ----------------
    check1, check2 = [], []
    for outcome in OUTCOMES:
        y = val[outcome].to_numpy().astype(np.float64)
        plain, reweighted = effect_points(y, t, ones), effect_points(y, t, weights)
        check1.append(prognostic_check(train, val, outcome, plain))
        shift = reweighted / plain - 1 if plain != 0 else float("inf")
        check2.append({
            "outcome": outcome,
            "plain_points": round(plain, 4),
            "reweighted_points": round(reweighted, 4),
            "shift_pct": round(100 * float(shift), 1),
            "limit_pct": round(100 * SHIFT_LIMIT, 1),
            "verdict": "FAIL" if abs(shift) > SHIFT_LIMIT else "PASS",
        })
    check1, check2 = pd.DataFrame(check1), pd.DataFrame(check2)

    old_rule = "PASS" if group_auc < OLD_AUC_LIMIT else "FAIL"
    new_rule = "FAIL" if ("FAIL" in set(check1["verdict"]) or "FAIL" in set(check2["verdict"])) else "PASS"

    OUT_JSON.write_text(json.dumps({
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "validation_rows": int(len(val)),
        "guess_the_group_auc": round(group_auc, 4),
        "day1_rule": {"auc_limit": OLD_AUC_LIMIT, "verdict": old_rule},
        "day4_limits": {"extra_credit_share_of_effect": EXTRA_CREDIT_LIMIT, "plain_vs_reweighted_shift": SHIFT_LIMIT},
        "check1_prognostic_score_balance": check1.to_dict(orient="records"),
        "check2_plain_versus_reweighted": check2.to_dict(orient="records"),
        "day4_rule_verdict": new_rule,
        "action_when_failed": "report reweighted numbers as primary and show the plain numbers beside them",
    }, indent=2))

    shown1 = ["outcome", "no_ad_rate_predicted_for_ad_group_pct", "no_ad_rate_predicted_for_holdout_pct",
              "extra_credit_points", "ci_low", "ci_high", "extra_credit_share_of_effect_pct", "verdict"]
    print("\n================ RANDOMIZATION CHECK, VERSION 2  (graded users) ================")
    print(f"\nDay 1 rule  (guess-the-group AUC below {OLD_AUC_LIMIT}):  AUC {group_auc:.4f}  ->  {old_rule}")
    print("\nCHECK 1. PROGNOSTIC SCORE BALANCE: would the ad group have done better with NO ad?")
    print(check1[shown1].to_string(index=False))
    print("\n  Is the prognostic score realistic? Predicted versus actual no-ad rate, holdout users:")
    print(check1[["outcome", "no_ad_rate_predicted_for_holdout_pct", "no_ad_rate_actual_for_holdout_pct"]].to_string(index=False))
    print(f"\n  Same gap on the Day 1 yardstick (SMD, limit {OLD_SMD_LIMIT}):")
    print(check1[["outcome", "smd_of_prognostic_score", "old_smd_rule_would_say"]].to_string(index=False))
    print(f"\nCHECK 2. PLAIN VERSUS REWEIGHTED (limit: {100 * SHIFT_LIMIT:.0f}% shift)")
    print(check2.to_string(index=False))
    print(f"\nDay 4 rule verdict: {new_rule}")
    if new_rule == "FAIL":
        print("Meaning: the groups differ where it counts. Report reweighted numbers as primary.")
    print(f"\nResults: {OUT_JSON}")
    print("=" * 80 + "\n")


if __name__ == "__main__":
    main()
