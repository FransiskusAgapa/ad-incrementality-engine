"""
Day 3, follow-up to the reweighting check: the corrected headline numbers.

What the comparison script found:
    The ad-group share is not exactly the same for every kind of user. Very active users
    were slightly MORE likely to be in the ad group. Because those users also visit far
    more, a plain "ad group minus holdout" comparison gives the ad credit for some visits
    that are really just "more active users on that side".

What this script does about it:
    Each user gets a weight that undoes the imbalance (a user who was less likely to land
    in their group counts for a little more). Then the key numbers are recomputed
    both ways, side by side, each with a 95% interval:

    A. WHY IT HAPPENS      users grouped by their chance of being in the ad group
    B. AVERAGE EFFECT      plain versus reweighted, for visits and for conversions
    C. S-LEARNER DECILES   measured uplift per decile, plain versus reweighted
    D. CONVERSIONS         the leaderboard, reweighted
    E. BUSINESS TABLE      plain versus reweighted

Run from the project root (after 08_compare_models.py):
    python scripts/09_reweighted_summary.py
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score

from uplift_learners import MODEL_SETTINGS
from uplift_metrics import bootstrap_qini, qini_curve

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
PREDS_DIR = PROCESSED_DIR / "preds"
MODELS_DIR = PROJECT_ROOT / "models"
OUT_JSON = PROJECT_ROOT / "reports" / "07_reweighted_summary.json"

FEATURE_COLS = [f"f{i}" for i in range(12)]
LEARNER_FILES = {"S-learner": "visit_s", "T-learner": "visit_t", "X-learner": "visit_x"}
RESPONSE = "Response model"
BEST = "S-learner"
N_BOOT = 200
TARGET_SHARES = [0.05, 0.10, 0.20, 0.30, 0.50]

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("reweighted_summary")


def wmean(values: np.ndarray, weights: np.ndarray) -> float:
    return float(np.sum(values * weights) / np.sum(weights))


def ate_points(y: np.ndarray, t: np.ndarray, w: np.ndarray) -> float:
    """Ad group rate minus holdout rate, in points, with each user counted w times."""
    ad, holdout = t == 1, t == 0
    return (wmean(y[ad], w[ad]) - wmean(y[holdout], w[holdout])) * 100


def ate_with_interval(y: np.ndarray, t: np.ndarray, w: np.ndarray, seed: int = 1) -> dict:
    """Average effect with a 95% interval from the same bootstrap idea as the scoreboard."""
    rng = np.random.default_rng(seed)
    draws = np.empty(N_BOOT)
    for b in range(N_BOOT):
        draws[b] = ate_points(y, t, rng.poisson(1.0, len(y)) * w)
    low, high = np.percentile(draws, [2.5, 97.5])
    return {"ate": round(ate_points(y, t, w), 4), "ci_low": round(float(low), 4), "ci_high": round(float(high), 4)}


def main() -> None:
    val = pd.read_parquet(PROCESSED_DIR / "val.parquet", columns=FEATURE_COLS + ["treatment", "visit", "conversion"])
    t = val["treatment"].to_numpy()
    visit = val["visit"].to_numpy().astype(np.float64)
    conversion = val["conversion"].to_numpy().astype(np.float64)
    ones = np.ones(len(val))

    log.info("Fitting the guess-the-group model on train ...")
    train = pd.read_parquet(PROCESSED_DIR / "train.parquet", columns=FEATURE_COLS + ["treatment"])
    guess_group = HistGradientBoostingClassifier(**MODEL_SETTINGS).fit(train[FEATURE_COLS], train["treatment"])
    chance = np.clip(guess_group.predict_proba(val[FEATURE_COLS])[:, 1], 0.50, 0.99)
    np.save(PREDS_DIR / "chance_of_ad_group.npy", chance.astype("float32"))
    overall = float(t.mean())
    weights = np.where(t == 1, overall / chance, (1 - overall) / (1 - chance))

    # ---------------- A. why it happens ----------------
    bands = pd.qcut(chance, q=[0, 0.25, 0.50, 0.75, 0.90, 1.0], labels=["lowest 25%", "25-50%", "50-75%", "75-90%", "top 10%"])
    why = []
    for band in bands.categories:
        m = np.asarray(bands == band)
        why.append({
            "users_by_chance_of_ad_group": band,
            "users": int(m.sum()),
            "estimated_chance_pct": round(100 * float(chance[m].mean()), 2),
            "actual_ad_group_share_pct": round(100 * float(t[m].mean()), 2),
            "holdout_visit_rate_pct": round(100 * float(visit[m & (t == 0)].mean()), 3),
            "holdout_conversion_rate_pct": round(100 * float(conversion[m & (t == 0)].mean()), 4),
        })
    why = pd.DataFrame(why)

    # ---------------- B. average effect ----------------
    log.info("B. Average effect, plain and reweighted, with intervals ...")
    ate_rows = []
    for name, y in [("visit", visit), ("conversion", conversion)]:
        plain, rew = ate_with_interval(y, t, ones), ate_with_interval(y, t, weights)
        ate_rows.append({
            "outcome": name,
            "plain_points": plain["ate"], "plain_ci": f"[{plain['ci_low']:.4f}, {plain['ci_high']:.4f}]",
            "reweighted_points": rew["ate"], "reweighted_ci": f"[{rew['ci_low']:.4f}, {rew['ci_high']:.4f}]",
            "change_pct": round(100 * (rew["ate"] / plain["ate"] - 1), 1),
            "reweighted_excludes_zero": bool(rew["ci_low"] > 0),
        })
    ate_table = pd.DataFrame(ate_rows)

    # ---------------- C. S-learner deciles ----------------
    scores = {name: np.load(PREDS_DIR / f"{f}.npy").astype(np.float64) for name, f in LEARNER_FILES.items()}
    scores[RESPONSE] = joblib.load(MODELS_DIR / "visit_t.joblib").m0.predict_proba(val[FEATURE_COLS])[:, 1]
    order = np.argsort(-scores[BEST])
    deciles = []
    for number, idx in enumerate(np.array_split(order, 10), start=1):
        deciles.append({
            "decile": number,
            "uplift_plain_points": round(ate_points(visit[idx], t[idx], ones[idx]), 4),
            "uplift_reweighted_points": round(ate_points(visit[idx], t[idx], weights[idx]), 4),
        })
    deciles = pd.DataFrame(deciles)

    # ---------------- D. conversions, reweighted ----------------
    log.info("D. Conversion leaderboard, reweighted (%d bootstrap rounds) ...", N_BOOT)
    conv_board, conv_draws = bootstrap_qini(conversion, t, scores, n_boot=N_BOOT, seed=1, sample_weight=weights, return_draws=True)
    conv_best = conv_board.iloc[0]["model"]
    conv_pairs = []
    for other in [m for m in scores if m != conv_best]:
        low, high = np.percentile(conv_draws[conv_best] - conv_draws[other], [2.5, 97.5])
        conv_pairs.append({"comparison": f"{conv_best} minus {other}", "ci_low": round(float(low), 5), "ci_high": round(float(high), 5),
                           "verdict": f"{conv_best} is better" if low > 0 else "too close to call"})
    conv_pairs = pd.DataFrame(conv_pairs)

    # ---------------- E. business table ----------------
    grid, gain_plain = qini_curve(visit, t, scores[BEST])
    _, gain_rew = qini_curve(visit, t, scores[BEST], sample_weight=weights)
    business = pd.DataFrame([{
        "target_top_pct": int(share * 100),
        "ad_spend_saved_pct": int(round((1 - share) * 100)),
        "extra_visits_kept_plain_pct": round(100 * float(np.interp(share, grid, gain_plain) / gain_plain[-1]), 1),
        "extra_visits_kept_reweighted_pct": round(100 * float(np.interp(share, grid, gain_rew) / gain_rew[-1]), 1),
        "if_targeted_at_random_pct": round(100 * share, 1),
    } for share in TARGET_SHARES])

    group_auc = float(roc_auc_score(t, chance))
    OUT_JSON.write_text(json.dumps({
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "validation_rows": int(len(val)), "bootstrap_rounds": N_BOOT,
        "guess_the_group_auc": round(group_auc, 4),
        "why_it_happens": why.to_dict(orient="records"),
        "average_effect": ate_table.to_dict(orient="records"),
        "s_learner_deciles_visit": deciles.to_dict(orient="records"),
        "conversion_leaderboard_reweighted": conv_board.to_dict(orient="records"),
        "conversion_head_to_head_reweighted": conv_pairs.to_dict(orient="records"),
        "business_table_s_learner": business.to_dict(orient="records"),
    }, indent=2))

    print("\n================ REWEIGHTED SUMMARY  (validation users) ================")
    print(f"\nGuess-the-group AUC: {group_auc:.4f}   (0.50 would mean a perfectly even coin flip)")
    print("\nA. WHY IT HAPPENS: users grouped by their estimated chance of being in the ad group")
    print(why.to_string(index=False))
    print("\nB. AVERAGE EFFECT OF THE AD (points)")
    print(ate_table.to_string(index=False))
    print(f"\nC. {BEST} DECILES, measured uplift on visits (points)")
    print(deciles.to_string(index=False))
    print("\nD. CONVERSIONS, reweighted leaderboard")
    print(conv_board.to_string(index=False))
    print(conv_pairs.to_string(index=False))
    print(f"\nE. BUSINESS TABLE for {BEST}")
    print(business.to_string(index=False))
    print(f"\nResults: {OUT_JSON}")
    print("=" * 72 + "\n")


if __name__ == "__main__":
    main()
