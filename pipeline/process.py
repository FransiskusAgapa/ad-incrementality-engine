"""
Pipeline station 1, PREPARE: cut the build set into a training set and a graded set.

Runs the same way in two places:
    on the laptop      python pipeline/process.py --input-dir data/processed --train-dir ... (see README)
    in a SageMaker Processing job, where SageMaker copies the data in and the results out.
The script only reads folders and writes folders. It never talks to S3 itself.

How rows are assigned (same rule as scripts/05_make_train_val.py, same seed):
    each row draws one random number between 0 and 1
        below the train share                     -> training set
        between the train share and train + val   -> graded set
        anything higher                           -> not used by this run
    A row can only fall in one range, so the two sets can never share a row.

--sample-fraction shrinks both sets (0.05 = 5 percent of the usual size) for cheap test runs.
"""

import argparse
import json
import logging
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 2026
BATCH_ROWS = 1_000_000
BUILD_FILE = "build_full.parquet"

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("process")


def parquet_reader():
    """Parquet files need the pyarrow library. If the container lacks it, install it once."""
    try:
        import pyarrow.parquet as pq
    except ImportError:
        log.info("pyarrow is missing in this container, installing it ...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "pyarrow==17.0.0"])  # pinned: the version recorded by run gi75ffk79noz
        import pyarrow.parquet as pq
    return pq


def describe(df: pd.DataFrame) -> dict:
    holdout = df["treatment"] == 0
    return {
        "rows": int(len(df)),
        "ad_group_share_pct": round(100 * float(df["treatment"].mean()), 4),
        "visit_rate_pct": round(100 * float(df["visit"].mean()), 4),
        "conversion_rate_pct": round(100 * float(df["conversion"].mean()), 4),
        "holdout_rows": int(holdout.sum()),
        "holdout_visits": int(df.loc[holdout, "visit"].sum()),
        "holdout_conversions": int(df.loc[holdout, "conversion"].sum()),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", default="/opt/ml/processing/input/build")
    parser.add_argument("--train-dir", default="/opt/ml/processing/output/train")
    parser.add_argument("--val-dir", default="/opt/ml/processing/output/val")
    parser.add_argument("--report-dir", default="/opt/ml/processing/output/report")
    parser.add_argument("--train-rows", type=int, default=2_000_000)
    parser.add_argument("--val-rows", type=int, default=2_000_000)
    parser.add_argument("--sample-fraction", type=float, default=1.0)
    args = parser.parse_args()
    if not 0 < args.sample_fraction <= 1:
        raise SystemExit("STOPPED: --sample-fraction must be above 0 and at most 1.")

    pq = parquet_reader()
    source_path = Path(args.input_dir) / BUILD_FILE
    if not source_path.exists():
        raise SystemExit(f"STOPPED: {source_path} not found. Files seen: {[p.name for p in Path(args.input_dir).glob('*')]}")
    source = pq.ParquetFile(source_path)
    total_rows = source.metadata.num_rows
    train_share = args.sample_fraction * args.train_rows / total_rows
    val_share = args.sample_fraction * args.val_rows / total_rows
    if train_share + val_share > 1:
        raise SystemExit("STOPPED: train plus graded set is larger than the build set.")
    log.info("Build set: %s rows. sample_fraction=%s -> about %s train rows and %s graded rows.",
             f"{total_rows:,}", args.sample_fraction, f"{int(train_share * total_rows):,}", f"{int(val_share * total_rows):,}")

    train_parts, val_parts = [], []
    for batch_number, batch in enumerate(source.iter_batches(batch_size=BATCH_ROWS)):
        df = batch.to_pandas()
        draw = np.random.default_rng(SEED + batch_number).random(len(df))
        train_parts.append(df[draw < train_share])
        val_parts.append(df[(draw >= train_share) & (draw < train_share + val_share)])
    train = pd.concat(train_parts, ignore_index=True)
    val = pd.concat(val_parts, ignore_index=True)
    overlap = len(set(train["row_id"]).intersection(val["row_id"]))
    if overlap:
        raise SystemExit(f"STOPPED: {overlap} rows landed in both sets.")

    for folder in (args.train_dir, args.val_dir, args.report_dir):
        Path(folder).mkdir(parents=True, exist_ok=True)
    train.to_parquet(Path(args.train_dir) / "train.parquet", index=False)
    val.to_parquet(Path(args.val_dir) / "val.parquet", index=False)

    manifest = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seed": SEED, "sample_fraction": args.sample_fraction,
        "source_file": BUILD_FILE, "source_rows": int(total_rows),
        "rows_in_both_sets": overlap,
        "sets": {"train": describe(train), "graded": describe(val)},
    }
    (Path(args.report_dir) / "prepare_manifest.json").write_text(json.dumps(manifest, indent=2))
    print("PREPARE DONE:", json.dumps({name: info["rows"] for name, info in manifest["sets"].items()}))


if __name__ == "__main__":
    main()
