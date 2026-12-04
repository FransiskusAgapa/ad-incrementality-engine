"""
Day 1, Step 6: randomization check.

Question this answers:
    "Are the ad group and the holdout group the same kind of people?"

Why it matters:
    If the two groups differ BEFORE the ad, any gap in conversions could come from
    that difference, not from the ad. A fair coin-flip assignment makes the groups alike.
    This script checks whether the data looks like a fair coin flip.

Two checks:
    1. Feature by feature: standardized mean difference (SMD).
    2. All features together: can a model guess the group from the features? (AUC)

Run from the project root:
    python scripts/02_randomization_check.py
"""

import logging
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import train_test_split

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PARQUET = PROJECT_ROOT / "data" / "raw" / "criteo_uplift_10pct.parquet"
REPORTS_DIR = PROJECT_ROOT / "reports"
OUT_CSV = REPORTS_DIR / "01_randomization_check.csv"

FEATURE_COLS = [f"f{i}" for i in range(12)]
GROUP_COL = "treatment"

SMD_LIMIT = 0.10          # common rule of thumb: below 0.10 = balanced
AUC_LIMIT = 0.55          # 0.50 = pure guessing; we allow a little noise
MODEL_ROWS = 400_000      # rows used for the "guess the group" model (keeps it fast)
SEED = 42

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("randomization_check")


def smd_table(df: pd.DataFrame) -> pd.DataFrame:
    """Check 1: compare each feature's average between the two groups."""
    ad = df[df[GROUP_COL] == 1]
    holdout = df[df[GROUP_COL] == 0]

    rows = []
    for col in FEATURE_COLS:
        mean_ad, mean_holdout = ad[col].mean(), holdout[col].mean()
        # "pooled spread": the typical spread of this feature across both groups
        pooled_spread = np.sqrt((ad[col].var() + holdout[col].var()) / 2)
        smd = (mean_ad - mean_holdout) / pooled_spread if pooled_spread > 0 else 0.0
        rows.append({
            "feature": col,
            "mean_ad_group": round(float(mean_ad), 4),
            "mean_holdout": round(float(mean_holdout), 4),
            "smd": round(float(smd), 4),
            "balanced": abs(smd) < SMD_LIMIT,
        })
    return pd.DataFrame(rows)


def guess_the_group_auc(df: pd.DataFrame) -> float:
    """Check 2: train a model to guess the group from the features. Return its AUC on unseen rows."""
    work = df.sample(n=min(MODEL_ROWS, len(df)), random_state=SEED)
    x_train, x_test, y_train, y_test = train_test_split(
        work[FEATURE_COLS], work[GROUP_COL], test_size=0.30, random_state=SEED, stratify=work[GROUP_COL]
    )
    model = HistGradientBoostingClassifier(max_iter=100, random_state=SEED)
    model.fit(x_train, y_train)
    return float(roc_auc_score(y_test, model.predict_proba(x_test)[:, 1]))


def main() -> None:
    log.info("Loading %s", SAMPLE_PARQUET)
    df = pd.read_parquet(SAMPLE_PARQUET)

    table = smd_table(df)
    log.info("Training the guess-the-group model on %s rows", f"{min(MODEL_ROWS, len(df)):,}")
    auc = guess_the_group_auc(df)

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    table.to_csv(OUT_CSV, index=False)

    worst = table.loc[table["smd"].abs().idxmax()]
    all_balanced = bool(table["balanced"].all())
    auc_ok = auc < AUC_LIMIT

    print("\n================ RANDOMIZATION CHECK ================")
    print("Check 1: feature by feature (SMD, balanced if |SMD| < %.2f)" % SMD_LIMIT)
    print(table.to_string(index=False))
    print(f"\nLargest |SMD|: {abs(worst['smd']):.4f} on {worst['feature']}")
    print(f"Check 1 result: {'PASS' if all_balanced else 'REVIEW'}")

    print(f"\nCheck 2: guess-the-group model AUC = {auc:.4f}  (0.50 = pure guessing, limit {AUC_LIMIT})")
    print(f"Check 2 result: {'PASS' if auc_ok else 'REVIEW'}")

    verdict = "PASS: the groups look like a fair coin flip" if (all_balanced and auc_ok) \
        else "REVIEW: the groups differ somewhere. Paste this to Claude before Step 7."
    print(f"\nVERDICT: {verdict}")
    print(f"Saved table to: {OUT_CSV}")
    print("=====================================================\n")


if __name__ == "__main__":
    main()
