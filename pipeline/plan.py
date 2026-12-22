"""
Pipeline station 6, PLAN: turn the graded model into a targeting table a person can use.

The question it answers:
    "If I can only show the ad to the top X percent of users, how much of the ad's
     total effect do I keep?"

One row per percent, from 1 to 100. Each row holds:
    kept_pct              share of the ad's extra outcomes kept when only the top X percent are targeted
    ci_low, ci_high       the 95 percent range for kept_pct (bootstrap)
    random_pct            what random targeting of X percent would keep (always X)
    times_better_than_random   kept_pct divided by random_pct
    uplift_points_in_target    the ad's measured effect among the targeted users, in points
    score_threshold       target a user when the model's score is at least this value

Everything is reweighted, the same way the grading station does it.

The API reads this table. It never runs the model. That is why serving costs nothing at idle.

Runs the same way on the laptop and in a SageMaker Processing job.
"""

import argparse
import json
import logging
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

PERCENTS = np.arange(1, 101)

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("plan")


def add_library_folder(given: str | None) -> None:
    candidates = [given, "/opt/ml/processing/input/lib", str(Path(__file__).resolve().parents[1] / "scripts")]
    for folder in candidates:
        if folder and (Path(folder) / "uplift_metrics.py").exists():
            sys.path.insert(0, str(folder))
            log.info("Recipe files loaded from: %s", folder)
            return
    raise SystemExit(f"STOPPED: uplift_metrics.py not found in any of: {[c for c in candidates if c]}")


def find_model_file(model_dir: Path) -> Path:
    plain = model_dir / "model.joblib"
    if plain.exists():
        return plain
    packed = model_dir / "model.tar.gz"
    if not packed.exists():
        raise SystemExit(f"STOPPED: no model.joblib or model.tar.gz in {model_dir}")
    unpacked = Path(tempfile.mkdtemp())
    with tarfile.open(packed) as archive:
        try:
            archive.extractall(unpacked, filter="data")
        except TypeError:
            archive.extractall(unpacked)
    return unpacked / "model.joblib"


def kept_share(grid: np.ndarray, gain: np.ndarray) -> np.ndarray:
    """Share of the total gain kept at each percent, as a percentage."""
    return 100.0 * np.interp(PERCENTS / 100.0, grid, gain) / gain[-1]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", default="/opt/ml/processing/input/model")
    parser.add_argument("--val-dir", default="/opt/ml/processing/input/val")
    parser.add_argument("--output-dir", default="/opt/ml/processing/output/plan")
    parser.add_argument("--lib-dir", default=None)
    parser.add_argument("--n-boot", type=int, default=200)
    parser.add_argument("--publish-dir", default=None,
                        help="Optional second folder for the same table. The pipeline points it at the fixed "
                             "'serving' location the API reads, so the API always sees the newest approved table.")
    args = parser.parse_args()

    add_library_folder(args.lib_dir)
    try:
        import pyarrow  # noqa: F401
    except ImportError:
        log.info("pyarrow is missing in this container, installing it ...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "pyarrow==17.0.0"])  # pinned: the version recorded by run gi75ffk79noz
    from uplift_metrics import _curve_from_sorted, _order

    bundle = joblib.load(find_model_file(Path(args.model_dir)))
    outcome, features = bundle["outcome"], bundle["features"]
    val = pd.read_parquet(Path(args.val_dir) / "val.parquet", columns=features + ["treatment", outcome])
    X = val[features]
    t = val["treatment"].to_numpy().astype(np.float64)
    y = val[outcome].to_numpy().astype(np.float64)
    n = len(val)
    log.info("Graded rows: %s | learner=%s | outcome=%s", f"{n:,}", bundle["learner"].name, outcome)

    # Same reweighting as the grading station.
    chance = np.clip(bundle["group"].predict_proba(X)[:, 1], 0.50, 0.99)
    overall = float(t.mean())
    weights = np.where(t == 1, overall / chance, (1 - overall) / (1 - chance))

    # Sort every user from highest model score to lowest, once.
    scores = np.asarray(bundle["learner"].predict_uplift(X), dtype=np.float64)
    order = _order(scores, 0)
    y_s, t_s, w_s, score_s = y[order], t[order], weights[order], scores[order]

    grid, gain = _curve_from_sorted(y_s, t_s, w_s)
    kept = kept_share(grid, gain)
    total_effect_points = float(gain[-1])

    # The ad's effect among only the targeted users, at each percent.
    total = np.cumsum(w_s)
    cut = np.searchsorted(total / total[-1], PERCENTS / 100.0, side="left").clip(0, n - 1)
    ad_w, hold_w = np.cumsum(w_s * t_s), np.cumsum(w_s * (1 - t_s))
    ad_y, hold_y = np.cumsum(w_s * t_s * y_s), np.cumsum(w_s * (1 - t_s) * y_s)
    with np.errstate(divide="ignore", invalid="ignore"):
        in_target = np.where((ad_w[cut] > 0) & (hold_w[cut] > 0), (ad_y[cut] / ad_w[cut] - hold_y[cut] / hold_w[cut]) * 100, np.nan)
    thresholds = score_s[cut]

    # Bootstrap: redraw the users many times to get a range for every row.
    log.info("Bootstrap: %d rounds ...", args.n_boot)
    rng = np.random.default_rng(7)
    draws = np.empty((args.n_boot, len(PERCENTS)))
    for b in range(args.n_boot):
        counts = rng.poisson(1.0, n).astype(np.float64) * w_s
        g, gb = _curve_from_sorted(y_s, t_s, counts)
        draws[b] = kept_share(g, gb)
    low, high = np.percentile(draws, [2.5, 97.5], axis=0)

    rows = [{
        "top_percent": int(p),
        "kept_pct": round(float(kept[i]), 1),
        "ci_low": round(float(low[i]), 1),
        "ci_high": round(float(high[i]), 1),
        "random_pct": float(p),
        "times_better_than_random": round(float(kept[i] / p), 2),
        "uplift_points_in_target": None if np.isnan(in_target[i]) else round(float(in_target[i]), 3),
        "score_threshold": float(thresholds[i]),
    } for i, p in enumerate(PERCENTS)]

    table = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "learner": bundle["learner"].name, "outcome": outcome, "settings": bundle.get("settings", "common"),
        "graded_rows": int(n), "bootstrap_rounds": args.n_boot,
        "total_effect_points": round(total_effect_points, 4),
        "how_to_read": "Targeting the top_percent of users ranked by the model keeps kept_pct of the ad's extra outcomes, "
                       "with a 95 percent range of ci_low to ci_high. Random targeting would keep random_pct.",
        "assumptions": [
            "Every ad shown costs about the same, so users not targeted equals ad volume saved.",
            "Measured on one past experiment. Future users are assumed to behave like these users.",
            "A kept_pct slightly above 100 means the remaining users contribute about zero, give or take noise.",
        ],
        "rows": rows,
    }
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "targeting_table.json").write_text(json.dumps(table, indent=2))
    if args.publish_dir:
        publish = Path(args.publish_dir)
        publish.mkdir(parents=True, exist_ok=True)
        (publish / "targeting_table.json").write_text(json.dumps(table, indent=2))
        log.info("Published a copy for the API: %s", publish / "targeting_table.json")

    shown = pd.DataFrame([r for r in rows if r["top_percent"] in (5, 10, 20, 30, 50)])
    print("\n================ TARGETING TABLE (reweighted, graded users) ================")
    print(shown[["top_percent", "kept_pct", "ci_low", "ci_high", "random_pct", "times_better_than_random", "uplift_points_in_target"]].to_string(index=False))
    print(f"\nPLAN DONE: 100 rows written to {out / 'targeting_table.json'} | total effect: {total_effect_points:.4f} points")


if __name__ == "__main__":
    main()
