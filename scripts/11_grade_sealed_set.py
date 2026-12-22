"""
Day 7: open the sealed replay set, ONCE.

On Day 1, one user in five (2,794,149 users) was set aside and never read again. No model learned
from them, no setting was chosen by looking at them, and no score was ever measured on them.
Every other number in this project comes from the graded set, which has been looked at many times.

This script grades the trained model on the sealed users with the SAME grader the pipeline uses
(pipeline/evaluate.py), so the two results can be compared line by line.

THE RULE: one look. The result is published whatever it says, and nothing is tuned afterward.
The script enforces the rule:
    - it writes an "opened" record BEFORE it reads the sealed file,
    - it refuses to run again once a result exists,
    - after a crash it will only finish the job for the SAME model file, never a different one.

Run from the project root:
    python scripts/11_grade_sealed_set.py
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_ROWS = 2_794_149          # from reports/02_split_manifest.json, written on Day 1


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def line(label: str, graded: dict | None, sealed: dict) -> str:
    def cell(a):
        return f"{a['benchmark_qini']:.5f}  margin {a['margin']:+.5f}  [{a['margin_ci_low']:+.5f}, {a['margin_ci_high']:+.5f}]"
    return f"  {label:<26} graded: {cell(graded) if graded else 'n/a':<58} sealed: {cell(sealed)}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sealed-file", default=str(ROOT / "data" / "processed" / "replay_full.parquet"))
    parser.add_argument("--model-dir", default=str(ROOT / "data" / "pipeline_local" / "visit_2m_b" / "model"))
    parser.add_argument("--graded-result", default=str(ROOT / "reports" / "09_pipeline_runs" / "local_visit_2m_two_benchmarks.json"))
    parser.add_argument("--opened-record", default=str(ROOT / "reports" / "13_sealed_set_opened.json"))
    parser.add_argument("--result", default=str(ROOT / "reports" / "13_sealed_set_grade.json"))
    parser.add_argument("--expected-rows", type=int, default=EXPECTED_ROWS)
    args = parser.parse_args()

    sealed_file, model_file = Path(args.sealed_file), Path(args.model_dir) / "model.joblib"
    opened_record, result_file = Path(args.opened_record), Path(args.result)

    # ---- the one-look rule ----
    if result_file.exists():
        print(f"STOPPED: the sealed set was already graded. The result is in {result_file.name}. There is no second look.")
        return 1
    for needed in (sealed_file, model_file):
        if not needed.exists():
            print(f"STOPPED: missing file: {needed}. Nothing was opened.")
            return 1
    model_hash = sha256(model_file)
    if opened_record.exists():
        earlier = json.loads(opened_record.read_text(encoding="utf-8"))
        if earlier["model_sha256"] != model_hash:
            print("STOPPED: the sealed set was already opened for a DIFFERENT model file. Grading another model on it "
                  "would be a second look. Nothing was read.")
            return 1
        print("An earlier run opened the sealed set for this same model and did not finish. Finishing that one run.")
    else:
        opened_record.parent.mkdir(parents=True, exist_ok=True)
        opened_record.write_text(json.dumps({
            "opened_at_utc": now(), "model_file": str(model_file.relative_to(ROOT)) if model_file.is_relative_to(ROOT) else model_file.name,
            "model_sha256": model_hash,
            "rule": "One look. The result is published whatever it says. Nothing is tuned afterward.",
        }, indent=2), encoding="utf-8")
        print(f"OPENED: recorded in {opened_record.name} before any sealed row was read.")

    # ---- grade with the pipeline's own grader, so nothing about the grading is new ----
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        (work / "val").mkdir()
        shutil.copyfile(sealed_file, work / "val" / "val.parquet")     # the grader expects this file name
        command = [sys.executable, str(ROOT / "pipeline" / "evaluate.py"), "--model-dir", str(model_file.parent),
                   "--val-dir", str(work / "val"), "--output-dir", str(work / "out")]
        finished = subprocess.run(command)
        if finished.returncode != 0:
            print("STOPPED: the grader failed. The opening is recorded, and no result was written. "
                  "Run this script again to finish the same look.")
            return 1
        evaluation = json.loads((work / "out" / "evaluation.json").read_text(encoding="utf-8"))

    if evaluation["graded_rows"] != args.expected_rows:
        print(f"STOPPED: the sealed file has {evaluation['graded_rows']:,} rows, and Day 1 recorded {args.expected_rows:,}. "
              "This is not the file that was sealed. No result was written.")
        return 1

    graded = json.loads(Path(args.graded_result).read_text(encoding="utf-8")) if Path(args.graded_result).exists() else None
    sealed_gate = evaluation["gate"]
    low, high = sealed_gate["margin_ci_low"], sealed_gate["margin_ci_high"]
    verdict = ("CONFIRMED: the learner beats every benchmark on untouched users, and the interval excludes zero." if low > 0 else
               "NOT CONFIRMED: on untouched users a benchmark is at least as good, and the interval excludes zero." if high < 0 else
               "TOO CLOSE TO CALL: on untouched users the interval of the margin includes zero.")

    result_file.write_text(json.dumps({
        "graded_at_utc": now(),
        "what_this_is": "The model's one grade on the sealed replay set: users set aside on Day 1 and never used for any decision.",
        "sealed_rows": evaluation["graded_rows"],
        "model_sha256": model_hash,
        "verdict": verdict,
        "sealed_set": evaluation,
        "graded_set_for_comparison": graded,
    }, indent=2), encoding="utf-8")

    print("\n================ THE SEALED SET, GRADED ONCE ================")
    print(f"Sealed users graded: {evaluation['graded_rows']:,}")
    print(f"Learner Qini (reweighted)   graded: {graded['qini']['model_reweighted'] if graded else 'n/a'}   sealed: {evaluation['qini']['model_reweighted']}")
    for label, sealed in sealed_gate["against"].items():
        print(line(f"against benchmark {label}", graded["gate"]["against"].get(label) if graded else None, sealed))
    print(f"Ad's average effect, reweighted (points)   graded: {graded['effect_points']['reweighted'] if graded else 'n/a'}   "
          f"sealed: {evaluation['effect_points']['reweighted']}")
    print(f"\nGate number on the sealed set (margin_ci_low, hardest benchmark: {sealed_gate['binding_benchmark']}): {low}")
    print(f"VERDICT: {verdict}")
    print(f"Saved: reports\\{result_file.name}")
    print("=============================================================\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
