"""
Day 8: what the edge is worth, in visits.

The headline result is a ranking score: the smart list leads the simple lists by a small margin
that stays above zero. A buyer cannot picture a ranking score. This script restates the same
comparison as a count:

    at each budget (show ads to the top 5, 10, 20, 30, 50 percent of users),
    how many extra visits per 1,000,000 users does each list produce,
    and how many MORE does the smart list produce than each simple list?

Three lists are compared, all from the same trained model file:
    smart                 the uplift learner (who does the ad change?)
    simple A              most active users, learned from holdout users only
    simple B              most active users, learned from all rows (the fair benchmark)

It reads the GRADED set, the same users every other number comes from. The sealed set is not
read. It was opened once on Day 7, and that was the one look.

Whatever comes out is written down, including budgets where the range crosses zero.

Run from the project root (a few minutes, no AWS, no cost):
    python scripts/13_edge_in_visits.py
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from edge import visits_table  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BUDGETS = [5, 10, 20, 30, 50]
NAMES = {"model": "smart list (uplift learner)",
         "response": "simple list A (most active, holdout users only)",
         "response_all": "simple list B (most active, all rows)"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", default=str(ROOT / "data" / "pipeline_local" / "visit_2m_b" / "model"))
    parser.add_argument("--graded-file", default=str(ROOT / "data" / "pipeline_local" / "std" / "val" / "val.parquet"))
    parser.add_argument("--report", default=str(ROOT / "reports" / "16_edge_in_visits.json"))
    parser.add_argument("--n-boot", type=int, default=200)
    args = parser.parse_args()

    model_file, graded_file = Path(args.model_dir) / "model.joblib", Path(args.graded_file)
    if "replay" in graded_file.name.lower():
        print("STOPPED: that is the sealed set. It was opened once on Day 7 and is not read again.")
        return 1
    for needed in (model_file, graded_file):
        if not needed.exists():
            print(f"STOPPED: missing file: {needed}. Nothing was computed.")
            return 1

    bundle = joblib.load(model_file)
    if "response_all" not in bundle:
        print("STOPPED: this model file has no all-rows benchmark. Retrain with pipeline/train.py first.")
        return 1
    outcome, features = bundle["outcome"], bundle["features"]
    graded = pd.read_parquet(graded_file, columns=features + ["treatment", outcome])
    X = graded[features]
    t = graded["treatment"].to_numpy()
    y = graded[outcome].to_numpy().astype(np.float64)
    print(f"Graded users: {len(graded):,} | learner: {bundle['learner'].name} | outcome: {outcome}")

    # The same reweighting as the grading station, so these numbers line up with the gate's.
    chance = np.clip(bundle["group"].predict_proba(X)[:, 1], 0.50, 0.99)
    overall = float(t.mean())
    weights = np.where(t == 1, overall / chance, (1 - overall) / (1 - chance))

    scores = {"model": bundle["learner"].predict_uplift(X),
              "response": bundle["response"].predict_proba(X)[:, 1],
              "response_all": bundle["response_all"].predict_proba(X)[:, 1]}
    print(f"Bootstrap: {args.n_boot} rounds, three lists, five budgets ...")
    table = visits_table(y, t, scores, BUDGETS, smart="model", weights=weights, n_boot=args.n_boot, seed=1)

    # The hardest comparison at each budget: the simple list that leaves the smart list the smallest low end.
    edges = table["smart_list_edge_over"]
    hardest = []
    for i, budget in enumerate(BUDGETS):
        against = min(edges, key=lambda name: edges[name][i]["low"])
        hardest.append({**edges[against][i], "against": against})

    report = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "what_this_is": "The smart list against each simple list, counted in extra visits per 1,000,000 users, "
                        "at five budgets. Measured on the graded set. The sealed set was not read.",
        "graded_rows": int(len(graded)), "learner": bundle["learner"].name, "outcome": outcome,
        "list_names": NAMES, "budgets_pct": BUDGETS,
        **table,
        "hardest_comparison_per_budget": hardest,
        "assumptions": [
            "Every ad shown costs about the same, so the same budget means the same number of users targeted.",
            "Measured on one past experiment. Future users are assumed to behave like these users.",
            "The graded set was reused for earlier decisions, so these numbers lean slightly optimistic. "
            "The sealed set showed the ranking margin about a quarter smaller.",
        ],
    }
    report_file = Path(args.report)
    report_file.parent.mkdir(parents=True, exist_ok=True)
    report_file.write_text(json.dumps(report, indent=2), encoding="utf-8")

    per = f"{table['per_users']:,}"
    print(f"\n================ EXTRA VISITS PER {per} USERS ================")
    print(f"Ad shown to everyone: about {table['extra_visits_ad_to_everyone']:,} extra visits\n")
    print(f"{'budget':>7}  {'smart list':>28}  {'simple list A':>28}  {'simple list B':>28}")
    for i, budget in enumerate(BUDGETS):
        cells = []
        for name in ("model", "response", "response_all"):
            r = table["lists"][name][i]
            cells.append(f"{r['extra_visits']:>7,} [{r['low']:,} to {r['high']:,}]")
        print(f"{budget:>6}%  {cells[0]:>28}  {cells[1]:>28}  {cells[2]:>28}")

    print(f"\n================ HOW MANY MORE VISITS THE SMART LIST GETS ================")
    print("(same number of ads shown, per " + per + " users, against the harder simple list at each budget)\n")
    print(f"{'budget':>7}  {'more visits':>12}  {'95% range':>20}  {'against':>10}  verdict")
    for budget, row in zip(BUDGETS, hardest):
        label = "A" if row["against"] == "response" else "B"
        print(f"{budget:>6}%  {row['more_visits']:>+12,}  {('[' + format(row['low'], '+,') + ' to ' + format(row['high'], '+,') + ']'):>20}  "
              f"{'simple ' + label:>10}  {row['verdict']}")
    print(f"\nSaved: reports\\{report_file.name}")
    print("=====================================================================\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
