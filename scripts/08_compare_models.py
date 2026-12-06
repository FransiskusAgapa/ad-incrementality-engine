"""
Day 3, Units 7 and 8: compare the learners fairly, try to break the result, translate it for a marketer.

Run from the project root (after 07_fit_learner.py has been run for s, t and x):
    python scripts/08_compare_models.py

Five parts:
    A. LEADERBOARD        Qini with a 95% interval for S, T, X and a plain RESPONSE model benchmark.
    B. HEAD TO HEAD       the DIFFERENCE between models, with an interval, on identical redraws.
    C. REWEIGHTING CHECK  were ad-group and holdout users equally likely everywhere? If not,
                          re-grade with each user weighted to correct for it. Do the conclusions hold?
    D. CONVERSIONS        the same rankings graded on the rarer outcome, conversion.
    E. BUSINESS TABLE     "target the top X% of users, keep Y% of the ad's extra visits".
"""

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score

from uplift_learners import MODEL_SETTINGS
from uplift_metrics import bootstrap_qini, qini_coefficient, qini_curve

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
PREDS_DIR = PROCESSED_DIR / "preds"
MODELS_DIR = PROJECT_ROOT / "models"
FIGURE = PROJECT_ROOT / "reports" / "figures" / "06_qini_visit.png"
OUT_JSON = PROJECT_ROOT / "reports" / "06_model_comparison.json"

FEATURE_COLS = [f"f{i}" for i in range(12)]
LEARNER_FILES = {"S-learner": "visit_s", "T-learner": "visit_t", "X-learner": "visit_x"}
RESPONSE = "Response model"
N_BOOT = 200
TARGET_SHARES = [0.05, 0.10, 0.20, 0.30, 0.50]

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("compare_models")


def interval(values: np.ndarray) -> tuple[float, float]:
    low, high = np.percentile(values, [2.5, 97.5])
    return float(low), float(high)


def main() -> None:
    missing = [f for f in LEARNER_FILES.values() if not (PREDS_DIR / f"{f}.npy").exists()]
    if missing:
        sys.exit(f"STOPPED: run 07_fit_learner.py first for: {missing}")

    val = pd.read_parquet(PROCESSED_DIR / "val.parquet", columns=FEATURE_COLS + ["treatment", "visit", "conversion"])
    t = val["treatment"].to_numpy()
    visit = val["visit"].to_numpy()
    conversion = val["conversion"].to_numpy()

    scores = {name: np.load(PREDS_DIR / f"{f}.npy").astype(np.float64) for name, f in LEARNER_FILES.items()}

    # The benchmark: rank users by how likely they are to visit WITHOUT any ad.
    # It answers "who visits?", not "who does the ad change?". M0 from the T-learner is exactly that model.
    t_learner = joblib.load(MODELS_DIR / "visit_t.joblib")
    scores[RESPONSE] = t_learner.m0.predict_proba(val[FEATURE_COLS])[:, 1]

    # ---------------- A. leaderboard ----------------
    log.info("A. Leaderboard on visits (%d bootstrap rounds) ...", N_BOOT)
    board, draws = bootstrap_qini(visit, t, scores, n_boot=N_BOOT, seed=1, return_draws=True)

    # ---------------- B. head to head ----------------
    best = board.iloc[0]["model"]
    pairs = []
    for other in [m for m in scores if m != best]:
        diff = draws[best] - draws[other]
        low, high = interval(diff)
        pairs.append({
            "comparison": f"{best} minus {other}",
            "difference": round(float(qini_coefficient(visit, t, scores[best]) - qini_coefficient(visit, t, scores[other])), 5),
            "ci_low": round(low, 5), "ci_high": round(high, 5),
            "verdict": f"{best} is better" if low > 0 else (f"{other} is better" if high < 0 else "too close to call"),
        })
    pairs = pd.DataFrame(pairs)

    # ---------------- C. reweighting check ----------------
    log.info("C. Reweighting check: fitting a model that guesses the group from the features ...")
    train = pd.read_parquet(PROCESSED_DIR / "train.parquet", columns=FEATURE_COLS + ["treatment"])
    guess_group = HistGradientBoostingClassifier(**MODEL_SETTINGS).fit(train[FEATURE_COLS], train["treatment"])
    chance = np.clip(guess_group.predict_proba(val[FEATURE_COLS])[:, 1], 0.50, 0.99)   # each user's chance of being in the ad group
    group_auc = float(roc_auc_score(t, chance))
    overall = float(t.mean())
    # A user who was LESS likely to land in their group counts for more, and the reverse. Average weight is about 1.
    weights = np.where(t == 1, overall / chance, (1 - overall) / (1 - chance))

    order = np.argsort(-scores[best])
    slices = np.array_split(order, 10)
    by_decile = pd.DataFrame({
        "decile": range(1, 11),
        "holdout_share_pct": [round(100 * float((t[i] == 0).mean()), 2) for i in slices],
        "avg_chance_of_ad_group_pct": [round(100 * float(chance[i].mean()), 2) for i in slices],
    })

    log.info("C. Re-grading with weights (%d bootstrap rounds) ...", N_BOOT)
    board_w, draws_w = bootstrap_qini(visit, t, scores, n_boot=N_BOOT, seed=1, sample_weight=weights, return_draws=True)
    ate_plain = (visit[t == 1].mean() - visit[t == 0].mean()) * 100
    ate_weighted = (np.average(visit[t == 1], weights=weights[t == 1]) - np.average(visit[t == 0], weights=weights[t == 0])) * 100
    check = board[["model", "qini"]].merge(board_w[["model", "qini", "ci_low", "ci_high", "beats_random"]], on="model", suffixes=("_plain", "_reweighted"))
    same_winner = board.iloc[0]["model"] == board_w.iloc[0]["model"]
    best_vs_response_w = interval(draws_w[best] - draws_w[RESPONSE]) if best != RESPONSE else (0.0, 0.0)

    # ---------------- D. conversions ----------------
    log.info("D. Same rankings graded on conversions (%d bootstrap rounds) ...", N_BOOT)
    board_conv = bootstrap_qini(conversion, t, scores, n_boot=N_BOOT, seed=1)
    ate_conv = (conversion[t == 1].mean() - conversion[t == 0].mean()) * 100

    # ---------------- E. business table ----------------
    grid, gain = qini_curve(visit, t, scores[best])
    business = pd.DataFrame([{
        "target_top_pct": int(share * 100),
        "ad_spend_saved_pct": int(round((1 - share) * 100)),
        "extra_visits_kept_pct": round(100 * float(np.interp(share, grid, gain) / gain[-1]), 1),
        "if_targeted_at_random_pct": round(100 * share, 1),
    } for share in TARGET_SHARES])

    # ---------------- chart ----------------
    FIGURE.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(8.5, 5.2))
    styles = {"S-learner": "-", "T-learner": "-", "X-learner": "-", RESPONSE: ":"}
    for name in board["model"]:
        g, q = qini_curve(visit, t, scores[name])
        row = board[board["model"] == name].iloc[0]
        ax.plot(g * 100, q, styles[name], linewidth=2, label=f"{name}  (Qini {row['qini']:+.3f})")
    ax.plot([0, 100], [0, gain[-1]], linestyle="--", color="grey", label="random targeting")
    ax.set_xlabel("Share of users targeted, best-ranked first (%)")
    ax.set_ylabel("Extra visits gained (points per ad-group user)")
    ax.set_title("Qini curves on 2 million validation users (outcome: visit)")
    ax.legend(loc="lower right", fontsize=9)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(FIGURE, dpi=130)

    OUT_JSON.write_text(json.dumps({
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "validation_rows": int(len(val)), "bootstrap_rounds": N_BOOT,
        "leaderboard_visit": board.to_dict(orient="records"),
        "head_to_head": pairs.to_dict(orient="records"),
        "reweighting_check": {
            "guess_the_group_auc": round(group_auc, 4),
            "ate_plain_points": round(float(ate_plain), 4), "ate_reweighted_points": round(float(ate_weighted), 4),
            "by_decile_of_best_model": by_decile.to_dict(orient="records"),
            "leaderboard_reweighted": board_w.to_dict(orient="records"),
            "same_winner": bool(same_winner),
            "best_minus_response_reweighted_ci": [round(best_vs_response_w[0], 5), round(best_vs_response_w[1], 5)],
        },
        "leaderboard_conversion": board_conv.to_dict(orient="records"),
        "business_table_best_model": {"model": best, "rows": business.to_dict(orient="records")},
    }, indent=2))

    # ---------------- report ----------------
    print("\n================ MODEL COMPARISON  (2 million validation users) ================")
    print("\nA. LEADERBOARD, outcome = visit   (Qini: 0 = no better than random)")
    print(board.to_string(index=False))

    print(f"\nB. HEAD TO HEAD: is {best} really better?   (difference in Qini, same redraws)")
    print(pairs.to_string(index=False))

    print("\nC. REWEIGHTING CHECK")
    print(f"   Can a model guess the group from the features?  AUC = {group_auc:.4f}   (0.50 = it cannot)")
    print(f"   Holdout share and estimated chance of ad group, by decile of {best}:")
    print("   " + by_decile.to_string(index=False).replace("\n", "\n   "))
    print(f"\n   Average effect, plain:      {ate_plain:.4f} points")
    print(f"   Average effect, reweighted: {ate_weighted:.4f} points")
    print("   Leaderboard after reweighting:")
    print("   " + check.to_string(index=False).replace("\n", "\n   "))
    print(f"   Same winner after reweighting: {'YES' if same_winner else 'NO'}")
    if best != RESPONSE:
        print(f"   {best} minus {RESPONSE}, reweighted: 95% CI [{best_vs_response_w[0]:+.5f}, {best_vs_response_w[1]:+.5f}]")

    print(f"\nD. SAME RANKINGS GRADED ON CONVERSIONS   (average effect {ate_conv:.4f} points)")
    print(board_conv.to_string(index=False))

    print(f"\nE. BUSINESS TABLE for {best}")
    print(business.to_string(index=False))

    print(f"\nChart:   {FIGURE}")
    print(f"Results: {OUT_JSON}")
    print("=" * 80 + "\n")


if __name__ == "__main__":
    main()
