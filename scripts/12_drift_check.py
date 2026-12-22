"""
Day 7: the drift check.

Compares a batch of new users with the users the model learned from, one feature at a time,
and reports the WORST feature's drift score (PSI, see scripts/drift.py).

It runs the check twice, so the check itself is proven:
    clean    a batch of sealed users, untouched            -> must score low
    shifted  the same batch with ONE feature moved on purpose -> must score high

Only the 12 features are read. Outcomes (visit, conversion) are never loaded, so this is not
a second look at the sealed result.

Run from the project root:
    python scripts/12_drift_check.py                     both batches, on this laptop, no AWS
    python scripts/12_drift_check.py --publish clean     also send the clean batch's score to CloudWatch
    python scripts/12_drift_check.py --publish shifted   also send the shifted batch's score (rings the drift alarm)
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from drift import psi, reading  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FEATURES = [f"f{i}" for i in range(12)]
ALARM_LINE = 0.25


def score_batch(old: pd.DataFrame, new: pd.DataFrame) -> dict:
    by_feature = {name: round(psi(old[name].to_numpy(), new[name].to_numpy()), 5) for name in FEATURES}
    worst = max(by_feature, key=by_feature.get)
    return {"by_feature": by_feature, "worst_feature": worst, "max_psi": by_feature[worst], "reading": reading(by_feature[worst])}


def show(title: str, result: dict) -> None:
    print(f"\n--- {title} ---")
    for name, score in result["by_feature"].items():
        print(f"  {name:<4} {score:>9.5f}  {reading(score)}")
    print(f"  WORST: {result['worst_feature']}  drift score {result['max_psi']}  ->  {result['reading']}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--old-file", default=str(ROOT / "data" / "pipeline_local" / "std" / "train" / "train.parquet"))
    parser.add_argument("--new-file", default=str(ROOT / "data" / "processed" / "replay_full.parquet"))
    parser.add_argument("--batch-rows", type=int, default=200_000)
    parser.add_argument("--shift-feature", default="f0")
    parser.add_argument("--shift-size", type=float, default=1.0, help="how far to move the feature, in standard deviations")
    parser.add_argument("--publish", choices=["clean", "shifted"], help="send this batch's worst score to CloudWatch")
    parser.add_argument("--report", default=str(ROOT / "reports" / "14_drift_check.json"))
    args = parser.parse_args()

    for needed in (args.old_file, args.new_file):
        if not Path(needed).exists():
            print(f"STOPPED: missing file: {needed}")
            return 1

    old = pd.read_parquet(args.old_file, columns=FEATURES)                 # the crowd the model learned from
    new_all = pd.read_parquet(args.new_file, columns=FEATURES)             # features only, never outcomes
    clean = new_all.sample(n=min(args.batch_rows, len(new_all)), random_state=2026).reset_index(drop=True)

    shifted = clean.copy()
    step = args.shift_size * float(old[args.shift_feature].std())
    shifted[args.shift_feature] = shifted[args.shift_feature] + step        # the planted problem

    results = {"clean": score_batch(old, clean), "shifted": score_batch(old, shifted)}
    print("\n================ DRIFT CHECK ================")
    print(f"Old pile: {len(old):,} training users.  New batch: {len(clean):,} sealed users, features only.")
    show("clean batch (nothing changed)", results["clean"])
    show(f"shifted batch ({args.shift_feature} moved up by {args.shift_size} standard deviations, on purpose)", results["shifted"])

    works = results["clean"]["max_psi"] < 0.10 and results["shifted"]["max_psi"] > ALARM_LINE
    print(f"\nVERDICT: {'PASS: the check stays quiet on a clean batch and catches a planted shift' if works else 'FAIL: the check did not separate the clean batch from the shifted one'}")

    report = {"checked_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "old_rows": int(len(old)),
              "batch_rows": int(len(clean)), "alarm_line": ALARM_LINE,
              "planted_shift": {"feature": args.shift_feature, "standard_deviations": args.shift_size},
              "check_works": works, **results}

    if args.publish:
        import boto3
        value = results[args.publish]["max_psi"]
        cloudwatch = boto3.Session(profile_name="portfolio", region_name="us-west-2").client("cloudwatch")
        cloudwatch.put_metric_data(Namespace="AIE", MetricData=[{"MetricName": "MaxFeaturePSI", "Value": value, "Unit": "None"}])
        report["published"] = {"batch": args.publish, "value": value, "at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        print(f"PUBLISHED to CloudWatch: MaxFeaturePSI = {value} (the {args.publish} batch)")

    Path(args.report).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved: reports\\{Path(args.report).name}")
    print("=============================================\n")
    return 0 if works else 1


if __name__ == "__main__":
    sys.exit(main())
