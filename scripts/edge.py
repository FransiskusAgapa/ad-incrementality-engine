"""
edge.py  -  turns a ranking score into something a buyer can count: extra visits.

The Qini coefficient says which list ranks users better. It is not a count of anything.
This file answers the buyer's question instead:

    "I can show ads to the top X percent of users. How many extra visits does each list
     get me, and how many more does the smart list get than the simple one?"

How one list is counted at one budget:
    1. Sort users best-first by that list's score.
    2. Take the top X percent.
    3. Inside that slice, compare ad-group users with holdout users. The coin flip put both
       kinds in every slice, so the gap is the visits the ad CAUSED there.
    4. Scale to "per 1,000,000 users in the audience".

The range comes from the same bootstrap as the scoreboard: every round, each user is counted
0, 1, 2 ... times, and everything is recounted. The SAME counts are used for every list in a
round, so the difference between two lists is compared on identical redraws.

No model is loaded here. The function only needs outcomes, groups and scores, which is why
it can be tested on a made-up world where the right answer is known in advance.
"""

from __future__ import annotations

import numpy as np

from uplift_metrics import _curve_from_sorted, _order

PER_USERS = 1_000_000


def _visits(y_sorted, t_sorted, w_sorted, shares, per_users):
    """Extra visits per `per_users` at each budget share, plus the total from showing the ad to everyone."""
    grid, gain = _curve_from_sorted(y_sorted, t_sorted, w_sorted)   # gain is in points per ad-group user
    return np.interp(shares, grid, gain) / 100.0 * per_users, gain[-1] / 100.0 * per_users


def verdict(low: float, high: float) -> str:
    if low > 0:
        return "smart list ahead"
    if high < 0:
        return "simple list ahead"
    return "too close to call"


def visits_table(y, t, scores_by_list: dict, budgets_pct, smart: str = "model", weights=None,
                 n_boot: int = 200, seed: int = 0, per_users: int = PER_USERS) -> dict:
    """Extra visits per list and per budget, and the smart list's edge over every other list.

    scores_by_list   {"model": scores, "simple": scores, ...}. Higher score = targeted first.
    budgets_pct      the budgets to report, as percents of the audience (for example [5, 10, 20]).
    smart            which key in scores_by_list is the smart list. Every other key is compared with it.
    weights          optional per-user weights (the reweighting used everywhere else in the project).
    """
    y = np.asarray(y, dtype=np.float64)
    t = np.asarray(t, dtype=np.float64)
    n = len(y)
    base_w = np.ones(n, dtype=np.float64) if weights is None else np.asarray(weights, dtype=np.float64)
    shares = np.asarray(budgets_pct, dtype=np.float64) / 100.0
    if smart not in scores_by_list:
        raise ValueError(f"'{smart}' is not one of the lists: {sorted(scores_by_list)}")

    orders = {name: _order(np.asarray(s, dtype=np.float64), seed) for name, s in scores_by_list.items()}
    point, everyone = {}, None
    for name, order in orders.items():
        point[name], everyone = _visits(y[order], t[order], base_w[order], shares, per_users)

    rng = np.random.default_rng(seed + 1)
    draws = {name: np.empty((n_boot, len(shares))) for name in orders}
    for b in range(n_boot):
        counts = rng.poisson(1.0, n).astype(np.float64) * base_w
        for name, order in orders.items():
            draws[name][b], _ = _visits(y[order], t[order], counts[order], shares, per_users)

    lists = {}
    for name in orders:
        low, high = np.percentile(draws[name], [2.5, 97.5], axis=0)
        lists[name] = [{"budget_pct": float(p), "extra_visits": round(float(point[name][i])),
                        "low": round(float(low[i])), "high": round(float(high[i]))}
                       for i, p in enumerate(budgets_pct)]

    edge = {}
    for name in orders:
        if name == smart:
            continue
        gap = draws[smart] - draws[name]                 # paired: same redraws on both sides
        low, high = np.percentile(gap, [2.5, 97.5], axis=0)
        edge[name] = [{"budget_pct": float(p),
                       "more_visits": round(float(point[smart][i] - point[name][i])),
                       "low": round(float(low[i])), "high": round(float(high[i])),
                       "verdict": verdict(float(low[i]), float(high[i]))}
                      for i, p in enumerate(budgets_pct)]

    return {"per_users": int(per_users), "bootstrap_rounds": int(n_boot),
            "extra_visits_ad_to_everyone": round(float(everyone)),
            "lists": lists, "smart_list_edge_over": edge}
