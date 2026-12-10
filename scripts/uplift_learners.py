"""
uplift_learners.py  -  the three recipes that turn ordinary models into uplift estimates.

    S-learner   one model, the treatment flag is just another input
    T-learner   two models, one per group, subtract
    X-learner   two models, then a second round where each group's model
                fills in the missing world for the other group

Every learner has the same two methods, so they can be swapped freely:
    fit(X, t, y)            learn from the training users
    predict_uplift(X)       estimated uplift for each user, as a fraction (0.01 = 1 point)

The model inside each recipe is a gradient-boosted tree model from scikit-learn.
"""

from __future__ import annotations

import logging
import time

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor

SEED = 2026
log = logging.getLogger("learners")

# One place for the settings of the model inside every recipe.
MODEL_SETTINGS = dict(
    max_iter=300,             # at most this many trees
    learning_rate=0.1,
    max_leaf_nodes=31,
    min_samples_leaf=200,     # a leaf must hold at least this many users (guards against chasing noise)
    early_stopping=True,      # stop adding trees when a held-back slice stops improving
    validation_fraction=0.1,
    n_iter_no_change=10,
    random_state=SEED,
)


# Settings for a RARE outcome (conversions: about 3 users in 1,000 say yes).
# Why a second set exists: with the settings above, a leaf of 200 users holds less than
# one conversion on average, so every tree chases single lucky users, the held-back slice
# never improves, and the model stops at its first chance (10 trees).
RARE_OUTCOME_SETTINGS = dict(
    MODEL_SETTINGS,
    min_samples_leaf=5000,    # a leaf of 5,000 users holds about 10 to 15 conversions: a pattern, not luck
    max_leaf_nodes=15,        # simpler trees, fewer ways to split on noise
    learning_rate=0.03,       # smaller steps, so one noisy tree cannot throw the model off
    max_iter=600,             # smaller steps need more of them
    n_iter_no_change=30,      # more patience before deciding "no more to learn"
)

# The dial: pick a set of settings by name.
SETTINGS_PROFILES = {"common": MODEL_SETTINGS, "rare": RARE_OUTCOME_SETTINGS}


def _classifier(settings: dict | None = None) -> HistGradientBoostingClassifier:
    """Predicts the chance of a yes/no outcome."""
    return HistGradientBoostingClassifier(**(settings or MODEL_SETTINGS))


def _regressor(settings: dict | None = None) -> HistGradientBoostingRegressor:
    """Predicts a number (used by the X-learner's second round)."""
    return HistGradientBoostingRegressor(**(settings or MODEL_SETTINGS))


def _fit(model, X, y, label: str):
    """Fit one model and report progress, so a long fit is never silent."""
    log.info("   fitting %s on %s users ...", label, f"{len(X):,}")
    started = time.time()
    model.fit(X, y)
    log.info("   %s done: %d trees in %.0f seconds", label, model.n_iter_, time.time() - started)
    return model


class _Recipe:
    """Shared start for the three recipes: remember which settings the models inside should use."""

    def __init__(self, settings: dict | None = None):
        self.settings = settings or MODEL_SETTINGS


class SLearner(_Recipe):
    """ONE model. The treatment flag sits next to the features as one more input."""

    name = "S-learner"

    def fit(self, X: pd.DataFrame, t: np.ndarray, y: np.ndarray) -> "SLearner":
        self.model = _fit(_classifier(self.settings), X.assign(treatment=t), y, "the single model")
        return self

    def predict_uplift(self, X: pd.DataFrame) -> np.ndarray:
        with_ad = self.model.predict_proba(X.assign(treatment=1))[:, 1]     # pretend everyone saw the ad
        without_ad = self.model.predict_proba(X.assign(treatment=0))[:, 1]  # pretend nobody did
        return with_ad - without_ad

    def models_trained(self) -> dict:
        return {"model": int(self.model.n_iter_)}


class TLearner(_Recipe):
    """TWO models. M1 learns from the ad group, M0 from the holdout. Uplift = M1 - M0."""

    name = "T-learner"

    def fit(self, X: pd.DataFrame, t: np.ndarray, y: np.ndarray) -> "TLearner":
        ad, holdout = t == 1, t == 0
        self.m1 = _fit(_classifier(self.settings), X[ad], y[ad], "M1 (ad group)")
        self.m0 = _fit(_classifier(self.settings), X[holdout], y[holdout], "M0 (holdout)")
        return self

    def predict_uplift(self, X: pd.DataFrame) -> np.ndarray:
        return self.m1.predict_proba(X)[:, 1] - self.m0.predict_proba(X)[:, 1]

    def models_trained(self) -> dict:
        return {"M1 (ad group)": int(self.m1.n_iter_), "M0 (holdout)": int(self.m0.n_iter_)}


class XLearner(_Recipe):
    """FOUR models, in two rounds.

    Round 1  M1 and M0, exactly like the T-learner.
    Round 2  an estimated effect for every single user:
               ad-group user:  what happened        minus  M0's guess of "without the ad"
               holdout user:   M1's guess of "with" minus  what happened
    Round 3  E1 learns the pattern in the ad group's estimated effects,
             E0 learns the pattern in the holdout's.
    Round 4  uplift = g * E0 + (1 - g) * E1,  where g = the chance of being in the ad group.
    """

    name = "X-learner"

    def fit(self, X: pd.DataFrame, t: np.ndarray, y: np.ndarray) -> "XLearner":
        ad, holdout = t == 1, t == 0

        # Round 1
        self.m1 = _fit(_classifier(self.settings), X[ad], y[ad], "M1 (ad group)")
        self.m0 = _fit(_classifier(self.settings), X[holdout], y[holdout], "M0 (holdout)")

        # Round 2: fill in each user's missing world with the OTHER group's model
        effect_ad = y[ad] - self.m0.predict_proba(X[ad])[:, 1]
        effect_holdout = self.m1.predict_proba(X[holdout])[:, 1] - y[holdout]

        # Round 3
        self.e1 = _fit(_regressor(self.settings), X[ad], effect_ad, "E1 (ad group effects)")
        self.e0 = _fit(_regressor(self.settings), X[holdout], effect_holdout, "E0 (holdout effects)")

        # Round 4 weight. The coin flip gave every user the same chance, so one number serves all.
        self.propensity = float(np.mean(t))
        return self

    def predict_uplift(self, X: pd.DataFrame) -> np.ndarray:
        g = self.propensity
        return g * self.e0.predict(X) + (1 - g) * self.e1.predict(X)

    def models_trained(self) -> dict:
        return {
            "M1 (ad group)": int(self.m1.n_iter_), "M0 (holdout)": int(self.m0.n_iter_),
            "E1 (ad group effects)": int(self.e1.n_iter_), "E0 (holdout effects)": int(self.e0.n_iter_),
        }


LEARNERS = {"s": SLearner, "t": TLearner, "x": XLearner}
