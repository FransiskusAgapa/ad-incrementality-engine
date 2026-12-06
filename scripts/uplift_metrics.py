"""
uplift_metrics.py  -  the scoreboard.

Every uplift model in this project is graded by the functions in this file.
It is written and tested BEFORE any model exists, so no model is graded by a
ruler that was built to flatter it.

The core idea (why this works without knowing any one person's true uplift):
    1. Sort users from highest predicted uplift to lowest.
    2. Take the top slice.
    3. Inside the slice, compare the ad group's outcome rate with the holdout's.
       The coin flip put both kinds of users in every slice, so that gap is real.

All "gain" values are in PERCENTAGE POINTS per ad-group user, so:
    - the Qini curve's last point equals the overall average effect (the Day 1 ATE)
    - numbers are comparable across datasets of different sizes
"""

from __future__ import annotations

import numpy as np
import pandas as pd

GRID_POINTS = 1000  # how many points along the curve are kept


def _order(scores: np.ndarray, seed: int = 0) -> np.ndarray:
    """Positions that sort users from highest score to lowest.

    Ties are broken at random (fixed seed). Without this, tied users would keep
    their file order, and file order could accidentally carry information.
    """
    rng = np.random.default_rng(seed)
    shuffled = rng.permutation(len(scores))
    return shuffled[np.argsort(-scores[shuffled], kind="stable")]


def _curve_from_sorted(y: np.ndarray, t: np.ndarray, w: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Qini curve for outcome y and group flag t that are ALREADY sorted best-first.

    w = how many times each user counts (used by the bootstrap). None means once each.
    Returns (share_targeted, gain_points) on an even grid from 0 to 1.
    """
    if w is None:
        w = np.ones(len(y), dtype=np.float64)
    treated = w * t
    control = w * (1 - t)

    n_t = np.cumsum(treated)             # ad-group users so far
    n_c = np.cumsum(control)             # holdout users so far
    y_t = np.cumsum(treated * y)         # ad-group outcomes so far
    y_c = np.cumsum(control * y)         # holdout outcomes so far

    # gain(k) = ad-group outcomes  minus  holdout outcomes scaled up to the ad group's size
    with np.errstate(divide="ignore", invalid="ignore"):
        scaled_holdout = np.where(n_c > 0, y_c * n_t / n_c, 0.0)
    gain = (y_t - scaled_holdout) / n_t[-1] * 100.0   # percentage points per ad-group user

    total = np.cumsum(w)
    share = total / total[-1]

    grid = np.linspace(0.0, 1.0, GRID_POINTS + 1)
    gain_on_grid = np.interp(grid, np.concatenate([[0.0], share]), np.concatenate([[0.0], gain]))
    return grid, gain_on_grid


def qini_curve(y, t, scores, seed: int = 0, sample_weight=None) -> tuple[np.ndarray, np.ndarray]:
    """Share of users targeted (best first) versus extra outcomes gained, in points.

    sample_weight (optional) = how much each user counts. Used by the reweighting
    check, which corrects for users whose chance of being in the ad group was not
    exactly the same as everyone else's.
    """
    y = np.asarray(y, dtype=np.float64)
    t = np.asarray(t, dtype=np.float64)
    order = _order(np.asarray(scores, dtype=np.float64), seed)
    w = None if sample_weight is None else np.asarray(sample_weight, dtype=np.float64)[order]
    return _curve_from_sorted(y[order], t[order], w)


def _area_over_random(grid: np.ndarray, gain: np.ndarray) -> float:
    """Area between the model's curve and the straight random-targeting line."""
    random_line = grid * gain[-1]
    return float(np.trapezoid(gain - random_line, grid))


def qini_coefficient(y, t, scores, seed: int = 0, sample_weight=None) -> float:
    """One number for the whole curve.

    > 0   ranks better than random
    = 0   no better than random      (ZERO is the no-skill mark, not 0.50)
    < 0   ranks worse than random
    Reading: the average number of extra points gained over random targeting,
    averaged across every possible share of users targeted.
    """
    grid, gain = qini_curve(y, t, scores, seed, sample_weight)
    return _area_over_random(grid, gain)


def uplift_at_top(y, t, scores, share: float = 0.10, seed: int = 0) -> dict:
    """Measured uplift inside the top `share` of users, in points."""
    y = np.asarray(y, dtype=np.float64)
    t = np.asarray(t, dtype=np.float64)
    order = _order(np.asarray(scores, dtype=np.float64), seed)
    k = max(1, int(round(share * len(y))))
    ys, ts = y[order][:k], t[order][:k]
    rate_ad = ys[ts == 1].mean() * 100 if (ts == 1).any() else float("nan")
    rate_holdout = ys[ts == 0].mean() * 100 if (ts == 0).any() else float("nan")
    return {
        "share": share,
        "users": int(k),
        "holdout_users": int((ts == 0).sum()),
        "rate_ad_group_pct": float(rate_ad),
        "rate_holdout_pct": float(rate_holdout),
        "uplift_points": float(rate_ad - rate_holdout),
    }


def decile_table(y, t, scores, seed: int = 0) -> pd.DataFrame:
    """Split users into 10 equal slices by predicted uplift. Decile 1 = the model's favourites."""
    y = np.asarray(y, dtype=np.float64)
    t = np.asarray(t, dtype=np.float64)
    order = _order(np.asarray(scores, dtype=np.float64), seed)
    ys, ts = y[order], t[order]
    rows = []
    for number, idx in enumerate(np.array_split(np.arange(len(ys)), 10), start=1):
        yy, tt = ys[idx], ts[idx]
        rate_ad = yy[tt == 1].mean() * 100
        rate_holdout = yy[tt == 0].mean() * 100
        rows.append({
            "decile": number,
            "users": len(idx),
            "holdout_users": int((tt == 0).sum()),
            "rate_ad_group_pct": round(float(rate_ad), 4),
            "rate_holdout_pct": round(float(rate_holdout), 4),
            "uplift_points": round(float(rate_ad - rate_holdout), 4),
        })
    return pd.DataFrame(rows)


def bootstrap_qini(y, t, scores_by_model: dict, n_boot: int = 200, seed: int = 0, confidence: float = 0.95,
                   sample_weight=None, return_draws: bool = False):
    """Qini coefficient for each model, with a confidence interval.

    How the interval is made (the bootstrap):
        Each round, every user is counted a random number of times: 0, 1, 2 ...
        (on average once). That is the same as redrawing the users at random with
        repeats allowed. The Qini coefficient is recomputed each round. The middle
        95 percent of those results is the interval.
    The SAME random counts are used for every model in a round, so models are
    compared on identical redraws.

    sample_weight (optional)  extra per-user weights for the reweighting check.
    return_draws=True         also returns every round's result per model, so the
                              DIFFERENCE between two models can be given an interval.
    """
    y = np.asarray(y, dtype=np.float64)
    t = np.asarray(t, dtype=np.float64)
    n = len(y)
    base_w = np.ones(n, dtype=np.float64) if sample_weight is None else np.asarray(sample_weight, dtype=np.float64)

    orders = {name: _order(np.asarray(s, dtype=np.float64), seed) for name, s in scores_by_model.items()}
    point = {}
    for name, order in orders.items():
        grid, gain = _curve_from_sorted(y[order], t[order], base_w[order])
        point[name] = _area_over_random(grid, gain)

    rng = np.random.default_rng(seed + 1)
    draws = {name: np.empty(n_boot) for name in orders}
    for b in range(n_boot):
        counts = rng.poisson(1.0, n).astype(np.float64) * base_w
        for name, order in orders.items():
            grid, gain = _curve_from_sorted(y[order], t[order], counts[order])
            draws[name][b] = _area_over_random(grid, gain)

    lo_q, hi_q = (1 - confidence) / 2 * 100, (1 + confidence) / 2 * 100
    rows = []
    for name in orders:
        low, high = np.percentile(draws[name], [lo_q, hi_q])
        rows.append({
            "model": name,
            "qini": round(point[name], 5),
            "ci_low": round(float(low), 5),
            "ci_high": round(float(high), 5),
            "beats_random": bool(low > 0),
        })
    table = pd.DataFrame(rows).sort_values("qini", ascending=False).reset_index(drop=True)
    return (table, draws) if return_draws else table
