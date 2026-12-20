"""
Day 3, Unit 3: test the scoreboard before any model exists.

It builds a small MADE-UP dataset where the true uplift of every user is known
(because we wrote the rule ourselves), then checks that the scoreboard gives
the right verdict on three rankings whose quality we already know:

    oracle    ranks users by their TRUE uplift      -> must score clearly above 0
    random    ranks users by pure chance            -> must score about 0
    reversed  ranks users worst-first               -> must score clearly below 0

If the scoreboard gets these three right, it can be trusted to grade real models.
Made-up data is used ONLY here, to test the ruler. Models are trained on real data.

Run from the project root:
    python scripts/06_scoreboard_selftest.py
"""

from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # draw to a file, no window needed
import matplotlib.pyplot as plt
import numpy as np

from uplift_metrics import bootstrap_qini, decile_table, qini_coefficient, qini_curve, uplift_at_top

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FIGURE = PROJECT_ROOT / "reports" / "figures" / "05_scoreboard_selftest.png"

N_USERS = 400_000
AD_GROUP_SHARE = 0.85
BASE_RATE = 0.04          # chance of the outcome with no ad
MAX_UPLIFT = 0.03         # the ad adds between 0 and 3 points, depending on the user
SEED = 7


def make_fake_world():
    """Users with ONE trait x between 0 and 1. The ad's true effect on a user is MAX_UPLIFT * x."""
    rng = np.random.default_rng(SEED)
    x = rng.random(N_USERS)
    true_uplift = MAX_UPLIFT * x
    t = (rng.random(N_USERS) < AD_GROUP_SHARE).astype(int)
    y = (rng.random(N_USERS) < BASE_RATE + t * true_uplift).astype(int)
    return x, true_uplift, t, y


def main() -> None:
    x, true_uplift, t, y = make_fake_world()
    rng = np.random.default_rng(SEED + 1)
    rankings = {
        "oracle (true uplift)": true_uplift,
        "random": rng.random(N_USERS),
        "reversed (worst first)": -true_uplift,
    }

    table = bootstrap_qini(y, t, rankings, n_boot=200, seed=SEED)
    result = {row["model"]: row for _, row in table.iterrows()}

    overall_ate = (y[t == 1].mean() - y[t == 0].mean()) * 100
    grid, gain = qini_curve(y, t, rankings["oracle (true uplift)"])
    top = uplift_at_top(y, t, rankings["oracle (true uplift)"], share=0.10)
    deciles = decile_table(y, t, rankings["oracle (true uplift)"])

    checks = [
        ("oracle scores above 0 and its interval excludes 0",
         result["oracle (true uplift)"]["ci_low"] > 0),
        ("random scores about 0 (its interval contains 0)",
         result["random"]["ci_low"] <= 0 <= result["random"]["ci_high"]),
        ("reversed scores below 0 and its interval excludes 0",
         result["reversed (worst first)"]["ci_high"] < 0),
        ("the curve ends at the overall average effect",
         abs(gain[-1] - overall_ate) < 1e-6),
        ("oracle top 10% shows more uplift than the average",
         top["uplift_points"] > overall_ate),
        ("oracle decile 1 shows more uplift than decile 10",
         deciles["uplift_points"].iloc[0] > deciles["uplift_points"].iloc[-1]),
    ]

    # ---- chart ----
    FIGURE.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(8, 5))
    for name, scores in rankings.items():
        g, q = qini_curve(y, t, scores)
        ax.plot(g * 100, q, label=f"{name}  (Qini {qini_coefficient(y, t, scores):+.3f})", linewidth=2)
    ax.plot([0, 100], [0, gain[-1]], linestyle="--", color="grey", label="random targeting line")
    ax.set_xlabel("Share of users targeted, best-ranked first (%)")
    ax.set_ylabel("Extra outcomes gained (points per ad-group user)")
    ax.set_title("Scoreboard self-test on made-up data with known uplift")
    ax.legend(loc="lower right", fontsize=9)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(FIGURE, dpi=130)

    # ---- report ----
    print("\n================ SCOREBOARD SELF-TEST ================")
    print("Made-up data: the true uplift of every user is known.\n")
    print(table.to_string(index=False))
    print(f"\nOverall average effect (ATE):     {overall_ate:.4f} points")
    print(f"Curve's last point:               {gain[-1]:.4f} points")
    print(f"Oracle, measured in its top 10%:  {top['uplift_points']:.4f} points")
    print("\n--- oracle by decile (decile 1 = ranked highest) ---")
    print(deciles[["decile", "holdout_users", "rate_ad_group_pct", "rate_holdout_pct", "uplift_points"]].to_string(index=False))
    print("\n--- checks ---")
    for label, ok in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    passed = all(ok for _, ok in checks)
    print(f"\nVERDICT: {'PASS: the scoreboard can be trusted to grade real models' if passed else 'FAIL: fix the scoreboard before grading any model'}")
    print(f"Chart saved to: {FIGURE}")
    print("======================================================\n")


if __name__ == "__main__":
    main()
