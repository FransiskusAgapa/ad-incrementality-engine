"""
drift.py  -  one number for "how different is this new crowd from the crowd the model learned from".

The number is the population stability index (PSI). For ONE feature:
    1. cut the feature's range into bins, using the OLD pile to decide where the cuts go
    2. for each bin, take the share of the old pile and the share of the new pile that fall in it
    3. for each bin:  (new share - old share) * ln(new share / old share)
    4. add the bins up

Two piles with the same shape give 0. The more the shapes differ, the larger the number.
A common reading, a rule of thumb and not a law:
    under 0.10    stable
    0.10 to 0.25  moving, look closer
    above 0.25    shifted, act

What PSI does not see: it looks at one feature at a time, so a change in how two features move
together is missed. And it says nothing about whether the model's answers got worse.
"""

from __future__ import annotations

import numpy as np

FLOOR = 1e-4     # an empty bin would mean dividing by zero, so every share is at least this


def bin_edges(old: np.ndarray, bins: int = 10) -> np.ndarray:
    """Cut points for the bins, decided by the OLD pile.

    A feature with only a few distinct values (many are like this: mostly one value, a few others)
    gets one bin per value, with the cuts halfway between neighbouring values. Cutting such a
    feature into equal-sized groups would put nearly everything in one bin and hide a shift.

    A feature with many distinct values gets cuts that put about the same number of old values
    in each bin."""
    distinct = np.unique(old)
    if len(distinct) <= 2 * bins:
        return (distinct[:-1] + distinct[1:]) / 2
    inner = np.quantile(old, np.linspace(0, 1, bins + 1)[1:-1])
    return np.unique(inner)


def shares(values: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """The share of the values that falls in each bin. A value equal to a cut point goes in the bin below it."""
    which_bin = np.searchsorted(edges, values, side="left")
    counts = np.bincount(which_bin, minlength=len(edges) + 1)
    return counts / counts.sum()


def psi_from_shares(old_share: np.ndarray, new_share: np.ndarray) -> float:
    old_share, new_share = np.maximum(old_share, FLOOR), np.maximum(new_share, FLOOR)
    return float(np.sum((new_share - old_share) * np.log(new_share / old_share)))


def psi(old: np.ndarray, new: np.ndarray, bins: int = 10) -> float:
    edges = bin_edges(old, bins)
    return psi_from_shares(shares(old, edges), shares(new, edges))


def reading(score: float) -> str:
    return "stable" if score < 0.10 else ("moving" if score <= 0.25 else "SHIFTED")
