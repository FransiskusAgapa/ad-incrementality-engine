"""
test_drift.py  -  proves the drift score on piles whose answer is known.

Run from the project root:
    python -m unittest discover -s tests
"""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from drift import psi, psi_from_shares, reading  # noqa: E402


class TheDriftScore(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(11)
        self.old = self.rng.normal(size=200_000)

    def test_the_worked_example_from_the_lesson(self):
        # old pile 50% and 50%, new pile 70% and 30%  ->  0.067 + 0.102 = about 0.17
        self.assertAlmostEqual(psi_from_shares(np.array([0.5, 0.5]), np.array([0.7, 0.3])), 0.1695, places=3)

    def test_the_same_pile_scores_zero(self):
        self.assertAlmostEqual(psi(self.old, self.old), 0.0, places=9)

    def test_a_fresh_sample_of_the_same_crowd_is_stable(self):
        self.assertLess(psi(self.old, self.rng.normal(size=50_000)), 0.01)

    def test_a_moved_crowd_is_caught(self):
        self.assertGreater(psi(self.old, self.rng.normal(size=50_000) + 1.0), 0.25)

    def test_a_small_move_reads_as_moving_not_shifted(self):
        score = psi(self.old, self.rng.normal(size=50_000) + 0.4)
        self.assertEqual(reading(score), "moving")

    def test_a_feature_with_many_repeated_values_still_works(self):
        old = self.rng.choice([0.0, 1.0, 2.0], size=100_000, p=[0.8, 0.15, 0.05])
        same = self.rng.choice([0.0, 1.0, 2.0], size=50_000, p=[0.8, 0.15, 0.05])
        moved = self.rng.choice([0.0, 1.0, 2.0], size=50_000, p=[0.3, 0.3, 0.4])
        self.assertLess(psi(old, same), 0.01)
        self.assertGreater(psi(old, moved), 0.25)

    def test_a_feature_that_is_mostly_one_value_still_shows_a_shift(self):
        # Nine in ten users have the value 0. Equal-sized bins would put everything in one bin
        # and report no drift at all. This is the case that caught the first version of the score.
        old = self.rng.choice([0.0, 1.0, 5.0], size=100_000, p=[0.90, 0.07, 0.03])
        same = self.rng.choice([0.0, 1.0, 5.0], size=50_000, p=[0.90, 0.07, 0.03])
        self.assertLess(psi(old, same), 0.01)
        self.assertGreater(psi(old, same + old.std()), 0.25)                 # every value moved up
        fewer_zeros = self.rng.choice([0.0, 1.0, 5.0], size=50_000, p=[0.50, 0.30, 0.20])
        self.assertGreater(psi(old, fewer_zeros), 0.25)                      # the mix changed

    def test_a_mostly_one_value_feature_with_many_other_values(self):
        old = np.where(self.rng.random(100_000) < 0.9, 0.0, self.rng.normal(size=100_000))
        moved = np.where(self.rng.random(50_000) < 0.9, 0.0, self.rng.normal(size=50_000)) + old.std()
        self.assertGreater(psi(old, moved), 0.25)

    def test_an_empty_bin_does_not_break_the_score(self):
        self.assertTrue(np.isfinite(psi(self.old, np.full(1000, 9.0))))


if __name__ == "__main__":
    unittest.main()
