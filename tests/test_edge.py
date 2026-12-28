"""
test_edge.py  -  proves the visits counter (scripts/edge.py) before its numbers are shown to anyone.

It builds a MADE-UP world where the right answer is known, because the rule is written here:
    the ad adds between 0 and 3 points to a user's chance of a visit, depending on the user.

In that world the arithmetic can be done by hand, per 1,000,000 users at a 20 percent budget:
    a perfect list picks the users the ad helps most (average effect 2.7 points)
        -> 200,000 users x 0.027 = 5,400 extra visits
    a random list picks average users (average effect 1.5 points)
        -> 200,000 users x 0.015 = 3,000 extra visits
    so the perfect list is ahead by 2,400.

The tests check that the counter finds those numbers, and that it does NOT invent an edge
where there is none.

Run from the project root:
    python -m unittest discover -s tests -p "test_edge.py"
"""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from edge import verdict, visits_table  # noqa: E402

N_USERS = 400_000
AD_GROUP_SHARE = 0.85
BASE_RATE = 0.04
MAX_UPLIFT = 0.03
SEED = 11
BUDGETS = [20, 100]


class TheVisitsCounterCanBeTrusted(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(SEED)
        x = rng.random(N_USERS)
        true_uplift = MAX_UPLIFT * x
        cls.t = (rng.random(N_USERS) < AD_GROUP_SHARE).astype(int)
        cls.y = (rng.random(N_USERS) < BASE_RATE + cls.t * true_uplift).astype(int)
        lists = {"perfect": true_uplift,
                 "random": np.random.default_rng(SEED + 1).random(N_USERS),
                 "perfect_copy": true_uplift.copy()}
        cls.table = visits_table(cls.y, cls.t, lists, BUDGETS, smart="perfect", n_boot=200, seed=SEED)
        cls.at20 = {name: rows[0] for name, rows in cls.table["lists"].items()}
        cls.edge20 = {name: rows[0] for name, rows in cls.table["smart_list_edge_over"].items()}
        cls.edge100 = {name: rows[1] for name, rows in cls.table["smart_list_edge_over"].items()}

    def test_a_perfect_list_gets_the_visits_worked_out_by_hand(self):
        row = self.at20["perfect"]
        self.assertLessEqual(row["low"], 5400)
        self.assertGreaterEqual(row["high"], 5400)

    def test_a_random_list_gets_the_visits_worked_out_by_hand(self):
        row = self.at20["random"]
        self.assertLessEqual(row["low"], 3000)
        self.assertGreaterEqual(row["high"], 3000)

    def test_the_edge_over_a_random_list_is_found_and_is_clear_of_zero(self):
        row = self.edge20["random"]
        self.assertLessEqual(row["low"], 2400)
        self.assertGreaterEqual(row["high"], 2400)
        self.assertGreater(row["low"], 0)
        self.assertEqual(row["verdict"], "smart list ahead")

    def test_no_edge_is_invented_between_two_identical_lists(self):
        row = self.edge20["perfect_copy"]
        self.assertEqual((row["more_visits"], row["low"], row["high"]), (0, 0, 0))
        self.assertEqual(row["verdict"], "too close to call")

    def test_when_everyone_is_targeted_no_list_is_ahead(self):
        for name, row in self.edge100.items():
            self.assertEqual((row["more_visits"], row["low"], row["high"]), (0, 0, 0), name)

    def test_showing_the_ad_to_everyone_matches_the_average_effect(self):
        average_effect = self.y[self.t == 1].mean() - self.y[self.t == 0].mean()
        self.assertEqual(self.table["extra_visits_ad_to_everyone"], round(average_effect * 1_000_000))

    def test_the_verdict_reads_the_low_end_not_the_size_of_the_lead(self):
        self.assertEqual(verdict(900, 4500), "smart list ahead")
        self.assertEqual(verdict(-1000, 7000), "too close to call")
        self.assertEqual(verdict(-4500, -900), "simple list ahead")

    def test_an_unknown_smart_list_is_refused(self):
        with self.assertRaises(ValueError):
            visits_table(self.y, self.t, {"a": self.y}, [20], smart="missing", n_boot=2)


if __name__ == "__main__":
    unittest.main()
