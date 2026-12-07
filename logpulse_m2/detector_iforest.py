"""Detectors B and C: Isolation Forest (trained on normal data only)."""
import numpy as np
from sklearn.ensemble import IsolationForest

from config import IF_QUANTILE, N_TREES, SEED


def fit_score(train, test, features):
    """Train on `train`, score `test`. Returns (scores, flags, cut_off).
    Lower score = more unusual. Flag = below the 1% most-unusual level seen in training."""
    model = IsolationForest(n_estimators=N_TREES, random_state=SEED).fit(train[features])
    cut = np.quantile(model.decision_function(train[features]), IF_QUANTILE)
    scores = model.decision_function(test[features])
    return scores, scores < cut, cut
