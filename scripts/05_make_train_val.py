"""
Day 3, Unit 2: carve a TRAIN set and a VALIDATION set out of the build set.

    TRAIN       the models learn from this.
    VALIDATION  the models are graded on this. They never see it while learning.

Both come from the BUILD set only. The sealed REPLAY set is not read.

How rows are assigned (fixed seed, so the same rows land in the same set every run):
    each build row draws one random number between 0 and 1
        below TRAIN_SHARE                          -> train
        between TRAIN_SHARE and TRAIN+VAL share    -> validation
        anything higher                            -> left unused (kept in reserve)
    A row can only fall in one range, so train and validation can never overlap.

Run from the project root:
    python scripts/05_make_train_val.py
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from tqdm import tqdm

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
BUILD_FULL = PROCESSED_DIR / "build_full.parquet"
TRAIN_FILE = PROCESSED_DIR / "train.parquet"
VAL_FILE = PROCESSED_DIR / "val.parquet"
MANIFEST = PROJECT_ROOT / "reports" / "04_train_val_manifest.json"

TARGET_TRAIN_ROWS = 2_000_000
TARGET_VAL_ROWS = 2_000_000
SEED = 2026          # a different seed from the Day 1 split, on purpose
BATCH_ROWS = 1_000_000

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("make_train_val")


def describe(df: pd.DataFrame) -> dict:
    """The facts that show a set looks like the population it came from."""
    return {
        "rows": int(len(df)),
        "ad_group_share_pct": round(100 * float(df["treatment"].mean()), 4),
        "visit_rate_pct": round(100 * float(df["visit"].mean()), 4),
        "conversion_rate_pct": round(100 * float(df["conversion"].mean()), 4),
        "holdout_rows": int((df["treatment"] == 0).sum()),
        "holdout_visits": int(df.loc[df["treatment"] == 0, "visit"].sum()),
        "holdout_conversions": int(df.loc[df["treatment"] == 0, "conversion"].sum()),
    }


def main() -> None:
    if TRAIN_FILE.exists() and VAL_FILE.exists() and MANIFEST.exists():
        log.info("Train and validation sets already exist. Nothing to do. Manifest: %s", MANIFEST)
        print(json.dumps(json.loads(MANIFEST.read_text()), indent=2))
        return

    source = pq.ParquetFile(BUILD_FULL)
    total_rows = source.metadata.num_rows
    train_share = TARGET_TRAIN_ROWS / total_rows
    val_share = TARGET_VAL_ROWS / total_rows
    if train_share + val_share > 1:
        raise ValueError("Train plus validation is larger than the build set.")

    log.info("Build set: %s rows. Taking about %s for train and %s for validation (seed %d).",
             f"{total_rows:,}", f"{TARGET_TRAIN_ROWS:,}", f"{TARGET_VAL_ROWS:,}", SEED)

    train_parts, val_parts = [], []
    with tqdm(total=total_rows, unit="rows", unit_scale=True, desc="assign") as bar:
        for batch_number, batch in enumerate(source.iter_batches(batch_size=BATCH_ROWS)):
            df = batch.to_pandas()
            rng = np.random.default_rng(SEED + batch_number)
            draw = rng.random(len(df))
            train_parts.append(df[draw < train_share])
            val_parts.append(df[(draw >= train_share) & (draw < train_share + val_share)])
            bar.update(len(df))

    train = pd.concat(train_parts, ignore_index=True)
    val = pd.concat(val_parts, ignore_index=True)

    overlap = len(set(train["row_id"]).intersection(val["row_id"]))

    train.to_parquet(TRAIN_FILE, index=False)
    val.to_parquet(VAL_FILE, index=False)

    manifest = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seed": SEED,
        "source_file": BUILD_FULL.name,
        "source_rows": total_rows,
        "rule": "Both sets come from the BUILD set. The REPLAY set is not read.",
        "rows_in_both_sets": overlap,
        "rows_left_in_reserve": int(total_rows - len(train) - len(val)),
        "sets": {
            "train": {"file": TRAIN_FILE.name, **describe(train)},
            "validation": {"file": VAL_FILE.name, **describe(val)},
        },
    }
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(manifest, indent=2))

    print("\n================ TRAIN AND VALIDATION SETS ================")
    table = pd.DataFrame({name: info for name, info in manifest["sets"].items()}).T.drop(columns="file")
    for col in ["rows", "holdout_rows", "holdout_visits", "holdout_conversions"]:
        table[col] = table[col].map(lambda v: f"{int(v):,}")
    print(table.T.to_string())
    print(f"\nRows that appear in BOTH sets: {overlap}  ({'OK' if overlap == 0 else 'PROBLEM, the two sets must not share rows'})")
    print(f"Build rows left in reserve:    {manifest['rows_left_in_reserve']:,}")
    print(f"Manifest saved to: {MANIFEST}")
    print("===========================================================\n")


if __name__ == "__main__":
    main()
