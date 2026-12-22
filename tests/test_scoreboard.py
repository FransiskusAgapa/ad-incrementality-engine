"""
test_scoreboard.py  -  proves the scoreboard (the Qini grader) before it is trusted to grade a model.

It builds a small MADE-UP world where the true effect of the ad on every user is known, because
the rule is written here. Then it checks that the scoreboard gives the right verdict on three
rankings whose quality is already known:

    oracle    ranks users by their TRUE uplift    -> must score above 0, interval clear of 0
    random    ranks users by pure chance          -> must score about 0, interval contains 0
    reversed  ranks users worst-first             -> must score below 0, interval clear of 0

This is the same test as scripts/06_scoreboard_selftest.py, written so it can fail a build.
If someone changes scripts/uplift_metrics.py and breaks the grader, this test turns red.

Run from the project root:
    python -m unittest discover -s tests
"""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from uplift_metrics import bootstrap_qini, decile_table, qini_curve, uplift_at_top  # noqa: E402

N_USERS = 400_000
AD_GROUP_SHARE = 0.85
BASE_RATE = 0.04          # chance of the outcome with no ad
MAX_UPLIFT = 0.03         # the ad adds between 0 and 3 points, depending on the user
SEED = 7


class TheScoreboardCanBeTrusted(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(SEED)
        x = rng.random(N_USERS)
        cls.true_uplift = MAX_UPLIFT * x
        cls.t = (rng.random(N_USERS) < AD_GROUP_SHARE).astype(int)
        cls.y = (rng.random(N_USERS) < BASE_RATE + cls.t * cls.true_uplift).astype(int)
        rankings = {"oracle": cls.true_uplift,
                    "random": np.random.default_rng(SEED + 1).random(N_USERS),
                    "reversed": -cls.true_uplift}
        table = bootstrap_qini(cls.y, cls.t, rankings, n_boot=200, seed=SEED)
        cls.result = {row["model"]: row for _, row in table.iterrows()}
        cls.average_effect = (cls.y[cls.t == 1].mean() - cls.y[cls.t == 0].mean()) * 100

    def test_a_perfect_ranking_scores_clearly_above_zero(self):
        self.assertGreater(self.result["oracle"]["ci_low"], 0)

    def test_a_random_ranking_scores_about_zero(self):
        self.assertLessEqual(self.result["random"]["ci_low"], 0)
        self.assertGreaterEqual(self.result["random"]["ci_high"], 0)

    def test_a_backwards_ranking_scores_clearly_below_zero(self):
        self.assertLess(self.result["reversed"]["ci_high"], 0)

    def test_the_curve_ends_at_the_average_effect(self):
        _, gain = qini_curve(self.y, self.t, self.true_uplift)
        self.assertAlmostEqual(gain[-1], self.average_effect, places=6)

    def test_the_best_ranked_users_show_more_uplift_than_average(self):
        top = uplift_at_top(self.y, self.t, self.true_uplift, share=0.10)
        self.assertGreater(top["uplift_points"], self.average_effect)

    def test_the_top_tenth_beats_the_bottom_tenth(self):
        deciles = decile_table(self.y, self.t, self.true_uplift)
        self.assertGreater(deciles["uplift_points"].iloc[0], deciles["uplift_points"].iloc[-1])


if __name__ == "__main__":
    unittest.main()
