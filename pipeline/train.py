"""
Pipeline station 2, TRAIN: fit the models and save them in one file.

Four models are fitted, because the grading station needs all four:
    1. the UPLIFT LEARNER         ranks users by how much the ad changes them (S, T or X recipe)
    2. the RESPONSE MODEL         ranks users by how active they are with no ad.
                                  Benchmark A. It learns from holdout users only (about 15 percent of the rows).
    3. the ALL-ROWS RESPONSE MODEL ranks users by how active they are, ad or no ad.
                                  Benchmark B. It learns from EVERY row, the same amount of data as the learner,
                                  so the learner cannot win just by having seen more users.
    4. the GUESS-THE-GROUP MODEL  each user's chance of being in the ad group (used for reweighting)

Runs the same way on the laptop and in a SageMaker Training job.
In a Training job, SageMaker puts the data in a channel folder, and whatever this script
saves in the model folder is zipped into model.tar.gz and stored in S3.

Leakage guard: models see f0..f11 only. exposure, visit and conversion are never features.
"""

import argparse
import json
import logging
import os
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

FEATURE_COLS = [f"f{i}" for i in range(12)]

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("train")


def add_library_folder(given: str | None) -> None:
    """The shared recipe files (uplift_learners.py, uplift_metrics.py) live in a 'lib' folder.
    In the cloud SageMaker mounts that folder as an input. On the laptop it is scripts/."""
    candidates = [given, os.environ.get("SM_CHANNEL_LIB"), "/opt/ml/input/data/lib", "/opt/ml/processing/input/lib",
                  str(Path(__file__).resolve().parents[1] / "scripts")]
    for folder in candidates:
        if folder and (Path(folder) / "uplift_learners.py").exists():
            sys.path.insert(0, str(folder))
            log.info("Recipe files loaded from: %s", folder)
            return
    raise SystemExit(f"STOPPED: uplift_learners.py not found in any of: {[c for c in candidates if c]}")


def read_parquet(path: Path, columns: list[str]) -> pd.DataFrame:
    try:
        import pyarrow  # noqa: F401
    except ImportError:
        log.info("pyarrow is missing in this container, installing it ...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "pyarrow==17.0.0"])  # pinned: the version recorded by run gi75ffk79noz
    return pd.read_parquet(path, columns=columns)


def main() -> None:
    hyper = json.loads(os.environ.get("SM_HPS", "{}"))   # settings SageMaker passes to a Training job
    parser = argparse.ArgumentParser()
    parser.add_argument("--train-dir", default=os.environ.get("SM_CHANNEL_TRAIN", "/opt/ml/input/data/train"))
    parser.add_argument("--model-dir", default=os.environ.get("SM_MODEL_DIR", "/opt/ml/model"))
    parser.add_argument("--lib-dir", default=None)
    parser.add_argument("--learner", choices=["s", "t", "x"], default=hyper.get("learner", "s"))
    parser.add_argument("--outcome", choices=["visit", "conversion"], default=hyper.get("outcome", "visit"))
    parser.add_argument("--settings", choices=["common", "rare"], default=hyper.get("settings", "common"),
                        help="common = tuned for visits. rare = larger leaves, smaller steps, more patience (for conversions).")
    parser.add_argument("--pack-model", action="store_true",
                        help="Also write model.tar.gz, the packed form the Model Registry needs. "
                             "A Training job packs the model by itself. A Processing job does not, so this flag does it.")
    args, _ = parser.parse_known_args()

    add_library_folder(args.lib_dir)
    from sklearn.ensemble import HistGradientBoostingClassifier
    from uplift_learners import LEARNERS, MODEL_SETTINGS, SETTINGS_PROFILES

    settings = SETTINGS_PROFILES[args.settings]

    train = read_parquet(Path(args.train_dir) / "train.parquet", FEATURE_COLS + ["treatment", args.outcome])
    X = train[FEATURE_COLS]
    t = train["treatment"].to_numpy()
    y = train[args.outcome].to_numpy()
    log.info("Training rows: %s | learner=%s | outcome=%s | settings=%s", f"{len(train):,}", args.learner, args.outcome, args.settings)

    started = time.time()
    learner = LEARNERS[args.learner](settings).fit(X, t, y)
    log.info("1 of 4 fitted: %s", learner.name)
    # Both benchmarks get the SAME settings as the learner, so the comparison stays fair.
    response = HistGradientBoostingClassifier(**settings).fit(X[t == 0], y[t == 0])
    log.info("2 of 4 fitted: response model, benchmark A (holdout users only, %s rows)", f"{int((t == 0).sum()):,}")
    # Benchmark B answers one question: is the learner better, or did it just see more data?
    # It predicts the outcome from the 12 features alone and never looks at the group.
    response_all = HistGradientBoostingClassifier(**settings).fit(X, y)
    log.info("3 of 4 fitted: all-rows response model, benchmark B (%s rows)", f"{len(train):,}")
    # Being in the ad group is common (85 percent), so this model always uses the common settings.
    group = HistGradientBoostingClassifier(**MODEL_SETTINGS).fit(X, t)
    log.info("4 of 4 fitted: guess-the-group model")
    seconds = round(time.time() - started, 1)

    model_dir = Path(args.model_dir)
    model_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump({"learner": learner, "response": response, "response_all": response_all, "group": group,
                 "learner_code": args.learner, "outcome": args.outcome, "settings": args.settings,
                 "features": FEATURE_COLS},
                model_dir / "model.joblib")
    report = {
        "learner": learner.name, "outcome": args.outcome, "training_rows": int(len(train)),
        "holdout_rows": int((t == 0).sum()), "outcome_events_in_holdout": int(y[t == 0].sum()),
        "settings": args.settings, "trees_per_model": learner.models_trained(),
        "trees_in_response_model": int(response.n_iter_),
        "all_rows_response_rows": int(len(train)), "trees_in_all_rows_response_model": int(response_all.n_iter_),
        "fit_seconds": seconds,
        "ad_group_share": round(float(np.mean(t)), 6),
    }
    (model_dir / "training_report.json").write_text(json.dumps(report, indent=2))
    if args.pack_model:
        with tarfile.open(model_dir / "model.tar.gz", "w:gz") as archive:
            archive.add(model_dir / "model.joblib", arcname="model.joblib")
            archive.add(model_dir / "training_report.json", arcname="training_report.json")
        log.info("Packed model.tar.gz for the Model Registry.")
    print("TRAIN DONE:", json.dumps(report))


if __name__ == "__main__":
    main()
