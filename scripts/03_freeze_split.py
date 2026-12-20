"""
Day 1, Step 7: freeze the 80/20 split.

What it does:
    Splits the full dataset into two sets, once, with a fixed seed:
        BUILD  (about 80%): everything we explore, train, and tune on.
        REPLAY (about 20%): locked away. Never looked at until Day 6, when it is
                            dripped in as "new traffic" to test the live system.
    It also writes a 10% working sample taken from BUILD only (fast to load for daily work),
    and a small manifest file that records exactly what was frozen.

Why a fixed seed:
    The same rows land in the same set on every run, on any machine. The split is a fact, not a mood.

Run from the project root:
    python scripts/03_freeze_split.py
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from tqdm import tqdm

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parents[1]
FULL_PARQUET = PROJECT_ROOT / "data" / "raw" / "criteo_uplift_full.parquet"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
BUILD_FULL = PROCESSED_DIR / "build_full.parquet"
REPLAY_FULL = PROCESSED_DIR / "replay_full.parquet"
BUILD_SAMPLE = PROCESSED_DIR / "build_10pct.parquet"
MANIFEST = PROJECT_ROOT / "reports" / "02_split_manifest.json"

REPLAY_FRACTION = 0.20
SAMPLE_FRACTION = 0.10
SEED = 42
BATCH_ROWS = 1_000_000

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("freeze_split")


class Tally:
    """Running totals for one set, so we can report its rates without loading it again."""

    def __init__(self) -> None:
        self.rows = 0
        self.treated = 0
        self.visits = 0
        self.conversions = 0

    def add(self, df: pd.DataFrame) -> None:
        self.rows += len(df)
        self.treated += int(df["treatment"].sum())
        self.visits += int(df["visit"].sum())
        self.conversions += int(df["conversion"].sum())

    def summary(self) -> dict:
        return {
            "rows": self.rows,
            "ad_group_share_pct": round(100 * self.treated / self.rows, 4),
            "visit_rate_pct": round(100 * self.visits / self.rows, 4),
            "conversion_rate_pct": round(100 * self.conversions / self.rows, 4),
        }


def main() -> None:
    if BUILD_FULL.exists() and REPLAY_FULL.exists() and BUILD_SAMPLE.exists() and MANIFEST.exists():
        log.info("Split already frozen. Nothing to do. Manifest: %s", MANIFEST)
        print(json.dumps(json.loads(MANIFEST.read_text()), indent=2))
        return

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)

    source = pq.ParquetFile(FULL_PARQUET)
    total_rows = source.metadata.num_rows
    log.info("Splitting %s rows: %.0f%% build, %.0f%% replay, seed %d",
             f"{total_rows:,}", 100 * (1 - REPLAY_FRACTION), 100 * REPLAY_FRACTION, SEED)

    build_part = BUILD_FULL.with_suffix(".parquet.part")
    replay_part = REPLAY_FULL.with_suffix(".parquet.part")
    build_writer = replay_writer = None
    build_tally, replay_tally = Tally(), Tally()
    sample_pieces = []
    next_row_id = 0

    with tqdm(total=total_rows, unit="rows", unit_scale=True, desc="split") as bar:
        for batch_number, batch in enumerate(source.iter_batches(batch_size=BATCH_ROWS)):
            df = batch.to_pandas()

            # row_id = the row's position in the original file. Makes every row traceable forever.
            df.insert(0, "row_id", np.arange(next_row_id, next_row_id + len(df), dtype="int64"))
            next_row_id += len(df)

            # One fixed "coin" per batch: same seed in, same assignment out, every run.
            rng = np.random.default_rng(SEED + batch_number)
            goes_to_replay = rng.random(len(df)) < REPLAY_FRACTION

            build_df = df[~goes_to_replay]
            replay_df = df[goes_to_replay]

            build_table = pa.Table.from_pandas(build_df, preserve_index=False)
            replay_table = pa.Table.from_pandas(replay_df, preserve_index=False)
            if build_writer is None:
                build_writer = pq.ParquetWriter(build_part, build_table.schema, compression="snappy")
                replay_writer = pq.ParquetWriter(replay_part, replay_table.schema, compression="snappy")
            build_writer.write_table(build_table)
            replay_writer.write_table(replay_table)

            build_tally.add(build_df)
            replay_tally.add(replay_df)
            sample_pieces.append(build_df.sample(frac=SAMPLE_FRACTION, random_state=SEED + batch_number))
            bar.update(len(df))

    build_writer.close()
    replay_writer.close()
    build_part.replace(BUILD_FULL)
    replay_part.replace(REPLAY_FULL)

    sample = pd.concat(sample_pieces, ignore_index=True)
    sample.to_parquet(BUILD_SAMPLE, index=False)
    sample_tally = Tally()
    sample_tally.add(sample)

    manifest = {
        "frozen_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seed": SEED,
        "replay_fraction": REPLAY_FRACTION,
        "source_file": FULL_PARQUET.name,
        "source_rows": total_rows,
        "rule": "REPLAY is not read by any script until Day 6.",
        "sets": {
            "build_full": {"file": BUILD_FULL.name, **build_tally.summary()},
            "replay_full": {"file": REPLAY_FULL.name, **replay_tally.summary()},
            "build_10pct": {"file": BUILD_SAMPLE.name, **sample_tally.summary()},
        },
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2))

    rows_ok = build_tally.rows + replay_tally.rows == total_rows

    print("\n================ SPLIT FROZEN ================")
    table = pd.DataFrame({name: info for name, info in manifest["sets"].items()}).T.drop(columns="file")
    table["rows"] = table["rows"].map(lambda v: f"{int(v):,}")
    print(table.to_string())
    print(f"\nBuild + replay = source rows?  {'YES' if rows_ok else 'NO, stop and find out why'}"
          f"  ({build_tally.rows:,} + {replay_tally.rows:,} = {build_tally.rows + replay_tally.rows:,})")
    print(f"Replay share: {100 * replay_tally.rows / total_rows:.2f}%")
    print(f"Manifest saved to: {MANIFEST}")
    print("==============================================\n")


if __name__ == "__main__":
    main()
