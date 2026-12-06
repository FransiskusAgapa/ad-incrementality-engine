"""
Day 3, Units 4 to 6: fit ONE uplift learner and grade it on the validation set.

Usage, from the project root:
    python scripts/07_fit_learner.py --learner s
    python scripts/07_fit_learner.py --learner t
    python scripts/07_fit_learner.py --learner x
Optional:  --outcome visit   (default)   or   --outcome conversion

What it does:
    1. Loads the train and validation sets (both from the BUILD set; replay is not read).
    2. Fits the chosen learner on TRAIN, using only f0..f11 as inputs.
    3. Predicts uplift for every VALIDATION user.
    4. Grades the ranking with the scoreboard: Qini with a 95% interval,
       measured uplift in the top 10%, and a decile table.
    5. Saves the predictions, the fitted learner, and a results file.
"""

import argparse
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from uplift_learners import LEARNERS, MODEL_SETTINGS
from uplift_metrics import bootstrap_qini, decile_table, qini_curve, uplift_at_top

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
TRAIN_FILE = PROCESSED_DIR / "train.parquet"
VAL_FILE = PROCESSED_DIR / "val.parquet"
PREDS_DIR = PROCESSED_DIR / "preds"
MODELS_DIR = PROJECT_ROOT / "models"
RESULTS_DIR = PROJECT_ROOT / "reports" / "05_models"

# Inputs must be known BEFORE the ad is shown. exposure, visit and conversion happen after.
FEATURE_COLS = [f"f{i}" for i in range(12)]
N_BOOT = 200

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("fit_learner")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--learner", choices=sorted(LEARNERS), required=True)
    parser.add_argument("--outcome", choices=["visit", "conversion"], default="visit")
    args = parser.parse_args()
    tag = f"{args.outcome}_{args.learner}"

    columns = FEATURE_COLS + ["treatment", args.outcome]
    train = pd.read_parquet(TRAIN_FILE, columns=columns)
    val = pd.read_parquet(VAL_FILE, columns=columns)
    log.info("Train %s rows, validation %s rows, outcome = %s", f"{len(train):,}", f"{len(val):,}", args.outcome)

    learner = LEARNERS[args.learner]()
    log.info("Fitting the %s ...", learner.name)
    started = time.perf_counter()
    learner.fit(train[FEATURE_COLS], train["treatment"].to_numpy(), train[args.outcome].to_numpy())
    fit_seconds = time.perf_counter() - started

    uplift = learner.predict_uplift(val[FEATURE_COLS])       # fraction: 0.01 = 1 point
    y = val[args.outcome].to_numpy()
    t = val["treatment"].to_numpy()

    log.info("Grading on validation (%d bootstrap rounds) ...", N_BOOT)
    qini = bootstrap_qini(y, t, {learner.name: uplift}, n_boot=N_BOOT, seed=1).iloc[0]
    top = uplift_at_top(y, t, uplift, share=0.10)
    deciles = decile_table(y, t, uplift)
    _, gain = qini_curve(y, t, uplift)
    overall_ate = (y[t == 1].mean() - y[t == 0].mean()) * 100

    points = uplift * 100
    spread = {
        "min": float(points.min()), "p10": float(np.percentile(points, 10)),
        "median": float(np.median(points)), "p90": float(np.percentile(points, 90)),
        "max": float(points.max()), "share_predicted_negative_pct": float((points < 0).mean() * 100),
    }

    PREDS_DIR.mkdir(parents=True, exist_ok=True)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    np.save(PREDS_DIR / f"{tag}.npy", uplift.astype("float32"))
    joblib.dump(learner, MODELS_DIR / f"{tag}.joblib")
    result = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "learner": learner.name, "outcome": args.outcome,
        "train_rows": int(len(train)), "validation_rows": int(len(val)),
        "features": FEATURE_COLS, "model_settings": MODEL_SETTINGS,
        "trees_per_model": learner.models_trained(), "fit_seconds": round(fit_seconds, 1),
        "qini": float(qini["qini"]), "qini_ci_low": float(qini["ci_low"]), "qini_ci_high": float(qini["ci_high"]),
        "beats_random": bool(qini["beats_random"]),
        "overall_ate_points": round(float(overall_ate), 4),
        "top_10pct": top, "predicted_uplift_points": spread,
        "deciles": deciles.to_dict(orient="records"),
    }
    (RESULTS_DIR / f"{tag}.json").write_text(json.dumps(result, indent=2))

    print(f"\n================ {learner.name.upper()}  |  outcome: {args.outcome} ================")
    print(f"Trained in {fit_seconds:.0f} s.  Trees per model: {learner.models_trained()}")
    print("\n--- what the model predicts (uplift in points) ---")
    print(f"  min {spread['min']:+.3f} | 10th pct {spread['p10']:+.3f} | median {spread['median']:+.3f} | "
          f"90th pct {spread['p90']:+.3f} | max {spread['max']:+.3f}")
    print(f"  users predicted to be pushed AWAY by the ad: {spread['share_predicted_negative_pct']:.1f}%")
    print("\n--- the grade (measured on validation users the model never saw) ---")
    print(f"  Qini coefficient: {qini['qini']:+.5f}   95% CI [{qini['ci_low']:+.5f}, {qini['ci_high']:+.5f}]")
    print(f"  Beats random targeting: {'YES (interval excludes zero)' if qini['beats_random'] else 'NOT SHOWN (interval includes zero)'}")
    print(f"  Average effect across everyone: {overall_ate:.4f} points   (curve's last point: {gain[-1]:.4f})")
    print(f"  Measured uplift in the model's top 10%: {top['uplift_points']:.4f} points "
          f"({top['uplift_points'] / overall_ate:.1f}x the average)")
    print("\n--- by decile (decile 1 = the model's favourites) ---")
    print(deciles[["decile", "holdout_users", "rate_ad_group_pct", "rate_holdout_pct", "uplift_points"]].to_string(index=False))
    print(f"\nSaved: {RESULTS_DIR / (tag + '.json')}")
    print("=" * 66 + "\n")


if __name__ == "__main__":
    main()
