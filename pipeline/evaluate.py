"""
Pipeline station 3, GRADE: score the model on users it never saw, and write the gate's number.

What it computes (all on the graded set):
    - each user's reweighting weight, from the guess-the-group model
    - the Qini coefficient of the uplift learner and of each benchmark, reweighted,
      each with a 95 percent interval (bootstrap)
          benchmark A: response model trained on holdout users only
          benchmark B: response model trained on all rows (same amount of data as the learner)
    - for each benchmark, the MARGIN: (uplift learner's Qini  minus  the benchmark's Qini),
      with a 95 percent interval
    - THE GATE NUMBER: the SMALLEST low end among those margins.
      The learner must beat EVERY benchmark. If the gate number is above 0, the learner is
      really better than "just target the most active users", not better by luck,
      and not better only because it saw more data.
    - the ad's average effect, plain and reweighted

It writes evaluation.json. The pipeline's Condition step reads gate.margin_ci_low from that file.

Runs the same way on the laptop and in a SageMaker Processing job.
"""

import argparse
import json
import logging
import os
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("evaluate")


def add_library_folder(given: str | None) -> None:
    candidates = [given, "/opt/ml/processing/input/lib", str(Path(__file__).resolve().parents[1] / "scripts")]
    for folder in candidates:
        if folder and (Path(folder) / "uplift_metrics.py").exists():
            sys.path.insert(0, str(folder))
            log.info("Recipe files loaded from: %s", folder)
            return
    raise SystemExit(f"STOPPED: uplift_metrics.py not found in any of: {[c for c in candidates if c]}")


def find_model_file(model_dir: Path) -> Path:
    """On the laptop the model is a plain file. From a Training job it arrives zipped as model.tar.gz."""
    plain = model_dir / "model.joblib"
    if plain.exists():
        return plain
    packed = model_dir / "model.tar.gz"
    if not packed.exists():
        raise SystemExit(f"STOPPED: no model.joblib or model.tar.gz in {model_dir}")
    unpacked = Path(tempfile.mkdtemp())
    with tarfile.open(packed) as archive:
        try:
            archive.extractall(unpacked, filter="data")   # refuses unsafe paths inside the archive
        except TypeError:                                  # older Python without the filter option
            archive.extractall(unpacked)
    return unpacked / "model.joblib"


def wmean(values: np.ndarray, weights: np.ndarray) -> float:
    return float(np.sum(values * weights) / np.sum(weights))


def effect_points(y: np.ndarray, t: np.ndarray, w: np.ndarray) -> float:
    ad, holdout = t == 1, t == 0
    return (wmean(y[ad], w[ad]) - wmean(y[holdout], w[holdout])) * 100


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", default="/opt/ml/processing/input/model")
    parser.add_argument("--val-dir", default="/opt/ml/processing/input/val")
    parser.add_argument("--output-dir", default="/opt/ml/processing/output/evaluation")
    parser.add_argument("--lib-dir", default=None)
    parser.add_argument("--n-boot", type=int, default=200)
    args = parser.parse_args()

    add_library_folder(args.lib_dir)
    try:
        import pyarrow  # noqa: F401
    except ImportError:
        log.info("pyarrow is missing in this container, installing it ...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "pyarrow==17.0.0"])  # pinned: the version recorded by run gi75ffk79noz
    from uplift_metrics import bootstrap_qini, qini_coefficient

    bundle = joblib.load(find_model_file(Path(args.model_dir)))
    outcome, features = bundle["outcome"], bundle["features"]
    val = pd.read_parquet(Path(args.val_dir) / "val.parquet", columns=features + ["treatment", outcome])
    X = val[features]
    t = val["treatment"].to_numpy()
    y = val[outcome].to_numpy().astype(np.float64)
    log.info("Graded rows: %s | learner=%s | outcome=%s", f"{len(val):,}", bundle["learner"].name, outcome)

    # Reweighting weights: undo the small tilt between the two groups.
    chance = np.clip(bundle["group"].predict_proba(X)[:, 1], 0.50, 0.99)
    overall = float(t.mean())
    weights = np.where(t == 1, overall / chance, (1 - overall) / (1 - chance))

    scores = {"model": bundle["learner"].predict_uplift(X), "response": bundle["response"].predict_proba(X)[:, 1]}
    benchmarks = {"response": "holdout_only"}
    if "response_all" in bundle:   # model files made before this benchmark existed do not have it
        scores["response_all"] = bundle["response_all"].predict_proba(X)[:, 1]
        benchmarks["response_all"] = "all_rows"
    log.info("Bootstrap: %d rounds ...", args.n_boot)
    board, draws = bootstrap_qini(y, t, scores, n_boot=args.n_boot, seed=1, sample_weight=weights, return_draws=True)
    row = {r["model"]: r for r in board.to_dict(orient="records")}

    # One margin per benchmark. The same bootstrap rounds are used for both sides, so the difference is paired.
    against = {}
    for key, label in benchmarks.items():
        low, high = np.percentile(draws["model"] - draws[key], [2.5, 97.5])
        against[label] = {
            "benchmark_qini": row[key]["qini"],
            "margin": round(float(row["model"]["qini"] - row[key]["qini"]), 5),
            "margin_ci_low": round(float(low), 5),
            "margin_ci_high": round(float(high), 5),
        }
    # The gate uses the hardest benchmark: the one that leaves the smallest low end.
    binding = min(against, key=lambda label: against[label]["margin_ci_low"])
    margin, margin_low, margin_high = (against[binding][k] for k in ("margin", "margin_ci_low", "margin_ci_high"))

    # Which library versions produced these numbers. The laptop and the cloud container differ,
    # and a model file only reloads reliably under the versions that wrote it.
    import platform
    import pyarrow
    import sklearn
    environment = {"python": platform.python_version(), "scikit_learn": sklearn.__version__, "numpy": np.__version__,
                   "pandas": pd.__version__, "pyarrow": pyarrow.__version__, "joblib": joblib.__version__}

    ones = np.ones(len(val))
    evaluation = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "learner": bundle["learner"].name, "outcome": outcome, "settings": bundle.get("settings", "common"),
        "graded_rows": int(len(val)), "bootstrap_rounds": args.n_boot,
        "qini": {
            "model_reweighted": row["model"]["qini"],
            "model_ci_low": row["model"]["ci_low"], "model_ci_high": row["model"]["ci_high"],
            "response_reweighted": row["response"]["qini"],
            "response_all_rows_reweighted": row["response_all"]["qini"] if "response_all" in row else None,
            "model_plain": round(qini_coefficient(y, t, scores["model"]), 5),
        },
        "gate": {
            "rule": "margin_ci_low must be at least the pipeline's qini_bar, against EVERY benchmark",
            "binding_benchmark": binding,
            "margin": round(float(margin), 5),
            "margin_ci_low": round(float(margin_low), 5),
            "margin_ci_high": round(float(margin_high), 5),
            "against": against,
        },
        "effect_points": {
            "plain": round(effect_points(y, t, ones), 4),
            "reweighted": round(effect_points(y, t, weights), 4),
        },
        "environment": environment,
    }
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "evaluation.json").write_text(json.dumps(evaluation, indent=2))
    print("")
    print("LEARNER AGAINST EACH BENCHMARK (Qini, reweighted)")
    print(f"  learner ({bundle['learner'].name}): {row['model']['qini']}")
    for label, a in against.items():
        verdict = "learner wins" if a["margin_ci_low"] > 0 else ("benchmark wins" if a["margin_ci_high"] < 0 else "too close to call")
        print(f"  benchmark {label:<13} {a['benchmark_qini']}   margin {a['margin']:+.5f}   "
              f"95% interval [{a['margin_ci_low']:+.5f}, {a['margin_ci_high']:+.5f}]   {verdict}")
    print(f"  gate uses: {binding}   gate number (margin_ci_low): {evaluation['gate']['margin_ci_low']}")
    print("")
    print("GRADE DONE:", json.dumps({k: v for k, v in evaluation["gate"].items() if k != "against"}),
          "| model Qini (reweighted):", evaluation["qini"]["model_reweighted"])


if __name__ == "__main__":
    main()
