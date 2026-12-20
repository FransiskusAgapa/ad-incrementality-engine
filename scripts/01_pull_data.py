"""
Day 1, Step 5: pull the Criteo Uplift dataset, build our own 10% sample, take a first look.

Run from the project root:
    python scripts/01_pull_data.py

What it does:
    1. Downloads the official file (tries several sources in order, stops at the first that works).
    2. Converts it to Parquet in small chunks, so it never needs much memory.
    3. Builds a reproducible 10% sample (same rows every run, because the random seed is fixed).
    4. Prints a first look at the sample: size, columns, group sizes, outcome rates.

Safe to re-run: every finished piece is reused, nothing is downloaded or converted twice.
"""

import hashlib
import logging
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import requests
from tqdm import tqdm

# ---------------------------------------------------------------------------
# Settings (one place, no values scattered through the code)
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT_ROOT / "data" / "raw"

FILE_NAME = "criteo-research-uplift-v2.1.csv.gz"
GZ_FILE = RAW_DIR / FILE_NAME
FULL_PARQUET = RAW_DIR / "criteo_uplift_full.parquet"
SAMPLE_PARQUET = RAW_DIR / "criteo_uplift_10pct.parquet"

# Tried in this order. The first one that answers wins.
SOURCES = [
    # Criteo's own page on Hugging Face
    f"https://huggingface.co/datasets/criteo/criteo-uplift/resolve/main/{FILE_NAME}",
    # The link on Criteo AI Lab's dataset page
    f"http://go.criteo.net/{FILE_NAME}",
    # A public GitHub copy used by another uplift library
    f"https://github.com/jszymon/uplift_sklearn_data/releases/download/Criteo/{FILE_NAME}",
]

EXPECTED_ROWS = 13_979_592          # the row count Criteo publishes for this file
SAMPLE_FRACTION = 0.10
SEED = 42                           # fixed seed = the same sample every run
CHUNK_ROWS = 1_000_000              # rows read per bite

FEATURE_COLS = [f"f{i}" for i in range(12)]
TREATMENT_COLS = ["treatment", "exposure"]
OUTCOME_COLS = ["visit", "conversion"]
DTYPES = {**{c: "float32" for c in FEATURE_COLS}, **{c: "int8" for c in TREATMENT_COLS + OUTCOME_COLS}}

CONNECT_TIMEOUT_S = 15
READ_TIMEOUT_S = 60

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("pull_data")


# ---------------------------------------------------------------------------
# 1. Download
# ---------------------------------------------------------------------------
def download_one(url: str, dest: Path) -> None:
    """Download one URL to dest. Writes to a .part file first, so a broken download never looks finished."""
    part = dest.with_suffix(dest.suffix + ".part")
    with requests.get(url, stream=True, timeout=(CONNECT_TIMEOUT_S, READ_TIMEOUT_S), allow_redirects=True) as resp:
        resp.raise_for_status()
        total = int(resp.headers.get("Content-Length", 0)) or None
        with open(part, "wb") as fh, tqdm(total=total, unit="B", unit_scale=True, desc="download") as bar:
            for block in resp.iter_content(chunk_size=1024 * 1024):
                fh.write(block)
                bar.update(len(block))
    part.replace(dest)


def download_with_fallback() -> None:
    """Try each source in order until one works."""
    if GZ_FILE.exists():
        log.info("Download already present, reusing %s", GZ_FILE)
        return

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    errors = []
    for number, url in enumerate(SOURCES, start=1):
        log.info("Source %d of %d: %s", number, len(SOURCES), url)
        try:
            download_one(url, GZ_FILE)
            log.info("Source %d worked", number)
            return
        except Exception as exc:  # one bad source must not stop the others
            log.warning("Source %d failed: %s", number, exc)
            errors.append(f"{url} -> {exc}")

    raise RuntimeError("Every download source failed:\n  " + "\n  ".join(errors))


def sha256_of(path: Path) -> str:
    """Fingerprint of the file, recorded so the exact data version is traceable."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# 2 + 3. Convert to Parquet in chunks, and build the 10% sample on the way
# ---------------------------------------------------------------------------
def convert_and_sample() -> None:
    if FULL_PARQUET.exists() and SAMPLE_PARQUET.exists():
        log.info("Parquet files already present, reusing them")
        return

    log.info("Converting to Parquet in chunks of %s rows (the slow part)", f"{CHUNK_ROWS:,}")
    full_part = FULL_PARQUET.with_suffix(".parquet.part")
    writer = None
    sample_pieces = []
    total_rows = 0

    reader = pd.read_csv(GZ_FILE, dtype=DTYPES, chunksize=CHUNK_ROWS)
    with tqdm(total=EXPECTED_ROWS, unit="rows", unit_scale=True, desc="convert") as bar:
        for chunk_number, chunk in enumerate(reader):
            chunk = chunk[FEATURE_COLS + TREATMENT_COLS + OUTCOME_COLS]  # fixed column order
            table = pa.Table.from_pandas(chunk, preserve_index=False)
            if writer is None:
                writer = pq.ParquetWriter(full_part, table.schema, compression="snappy")
            writer.write_table(table)

            # A different-but-fixed seed per chunk: random within the chunk, identical on every run.
            sample_pieces.append(chunk.sample(frac=SAMPLE_FRACTION, random_state=SEED + chunk_number))

            total_rows += len(chunk)
            bar.update(len(chunk))
    if writer is not None:
        writer.close()
    full_part.replace(FULL_PARQUET)

    sample = pd.concat(sample_pieces, ignore_index=True)
    sample.to_parquet(SAMPLE_PARQUET, index=False)

    log.info("Full file:   %s rows -> %s (%.0f MB)", f"{total_rows:,}", FULL_PARQUET.name, FULL_PARQUET.stat().st_size / 1e6)
    log.info("10%% sample:  %s rows -> %s (%.0f MB)", f"{len(sample):,}", SAMPLE_PARQUET.name, SAMPLE_PARQUET.stat().st_size / 1e6)

    if total_rows == EXPECTED_ROWS:
        log.info("Row count check PASSED: %s rows, matches what Criteo publishes", f"{total_rows:,}")
    else:
        log.warning("Row count check: got %s rows, Criteo publishes %s. Find out why before going further.",
                    f"{total_rows:,}", f"{EXPECTED_ROWS:,}")


# ---------------------------------------------------------------------------
# 4. First look
# ---------------------------------------------------------------------------
def first_look(df: pd.DataFrame) -> None:
    """Print the facts we need before any modeling."""
    feature_cols = [c for c in df.columns if c not in TREATMENT_COLS + OUTCOME_COLS]

    print("\n================ FIRST LOOK (10% sample) ================")
    print(f"Rows:            {len(df):,}")
    print(f"Columns:         {len(df.columns)}")
    print(f"Feature columns: {feature_cols}")
    print(f"Missing values:  {int(df.isna().sum().sum()):,}")

    n_treated = int((df["treatment"] == 1).sum())
    n_control = int((df["treatment"] == 0).sum())
    print("\n--- Group sizes ---")
    print(f"Ad group (treatment=1):      {n_treated:,}  ({n_treated / len(df):.1%})")
    print(f"Holdout group (treatment=0): {n_control:,}  ({n_control / len(df):.1%})")

    print("\n--- Outcome rates, whole sample ---")
    print(f"Visit rate:      {df['visit'].mean():.4%}")
    print(f"Conversion rate: {df['conversion'].mean():.4%}")

    print("\n--- Outcome rates by group (the raw gap is our first hint of the ad's effect) ---")
    by_group = df.groupby("treatment")[OUTCOME_COLS].mean()
    by_group.index = by_group.index.map({0: "holdout (0)", 1: "ad group (1)"})
    by_group.index.name = "group"
    print((by_group * 100).round(4).to_string())
    print("(values are percentages)")

    print("\n--- First 3 rows ---")
    print(df.head(3).to_string())
    print("=========================================================\n")


def main() -> None:
    download_with_fallback()
    log.info("File fingerprint (sha256): %s", sha256_of(GZ_FILE))
    convert_and_sample()
    first_look(pd.read_parquet(SAMPLE_PARQUET))


if __name__ == "__main__":
    main()
