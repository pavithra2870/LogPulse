"""How many problems in the next 5 minutes, with a range that is right about 9 times in 10.

    python -m backend.live.forecaster       (a few seconds; also run by backend.live.learn)

A small CatBoost model reads the last six 5-minute counts and the write traffic, and predicts the
change. The range comes from split conformal prediction: its errors on a later stretch of the past
that it was not fitted on. Only the past before the replay is used.
How it compares with other methods: backend/models/forecast.py
"""
import calendar
import json
import sqlite3
import time
from functools import lru_cache

import numpy as np
from catboost import CatBoostRegressor

from backend import config

from . import detector as D

KINDS = ["predicted_failure", "stalled_write", "write_error"]     # the problems common enough to learn from
LAGS, LEVEL = 6, 0.9
MODEL = config.HDFS_AGENT_OUT / "forecast_5min.cbm"
INFO = config.HDFS_AGENT_OUT / "forecast_5min.json"


def features(recent, traffic, kind):
    """recent = counts of the last six 5-minute periods, newest first."""
    now = recent[0]
    return [now] + [v - now for v in recent[1:]] + [traffic, KINDS.index(kind)]


def past():
    """Counts and new blocks per 5 minutes, up to where the replay starts."""
    history = json.loads((config.HDFS_AGENT_OUT / "history.json").read_text())
    until = json.loads((config.HDFS_AGENT_OUT / "baseline.json").read_text())["learned_until"]
    split = calendar.timegm(time.strptime(until, "%Y-%m-%d %H:%M:%S")) // 300
    db = sqlite3.connect(f"file:{(config.HDFS_OUT / 'live.db').as_posix()}?mode=ro", uri=True)
    new = {}
    for minute, n in db.execute("select minute,new_blocks from minutes"):
        b = calendar.timegm(time.strptime(minute, "%Y-%m-%d %H:%M:%S")) // 300
        new[b] = new.get(b, 0) + n
    first = min(new)
    y = {k: np.zeros(split - first) for k in KINDS}
    for k in KINDS:
        for b, v in history["series_5min"].get(k, {}).items():
            if int(b) < split:
                y[k][int(b) - first] = v
    return y, np.array([new.get(b, 0) for b in range(first, split)], float)


def train():
    y, traffic = past()
    fit, check = [], []                          # (kind, period): first half fits, next quarter sizes the range
    for k in KINDS:
        start = max(int(np.argmax(y[k] > 0)) + LAGS, 1)        # the early model only starts partway through the past
        rows = [i for i in range(start, len(y[k])) if traffic[i - 1] >= 500]
        a, b = len(rows) // 2, 3 * len(rows) // 4
        fit += [(k, i) for i in rows[:a]]
        check += [(k, i) for i in rows[a:b] if y[k][i - 1] >= D.MIN_COUNT]

    def x(k, i):
        return features([y[k][i - j] for j in range(1, LAGS + 1)], traffic[i - 1], k)

    model = CatBoostRegressor(iterations=300, depth=4, learning_rate=0.03, loss_function="MAE", random_seed=1, verbose=0, allow_writing_files=False)
    model.fit([x(k, i) for k, i in fit], [y[k][i] - y[k][i - 1] for k, i in fit])
    guess = np.maximum([y[k][i - 1] for k, i in check] + model.predict([x(k, i) for k, i in check]), 0)
    spread = np.abs(np.array([y[k][i] for k, i in check]) - guess) / np.sqrt(guess + 1)
    q = float(np.quantile(spread, min(1.0, np.ceil((len(spread) + 1) * LEVEL) / len(spread)), method="higher"))
    model.save_model(str(MODEL))
    INFO.write_text(json.dumps({"width": q, "level": LEVEL, "fitted_on": len(fit), "range_sized_on": len(check)}, indent=1))
    load.cache_clear()
    return len(fit), len(check), q


@lru_cache(maxsize=1)
def load():
    """None when the model has not been built; the agent then uses past moments instead."""
    if not MODEL.exists() or not INFO.exists():
        return None
    model = CatBoostRegressor()
    model.load_model(str(MODEL))
    return model, json.loads(INFO.read_text())["width"]


def predict(recent, traffic, kind):
    """(expected, low, high) for the next 5 minutes, or None."""
    if kind not in KINDS or load() is None:
        return None
    model, width = load()
    guess = max(0.0, recent[0] + float(model.predict([features(recent, traffic, kind)])[0]))
    half = width * (guess + 1) ** 0.5
    return round(guess), round(max(0.0, guess - half)), round(guess + half)


if __name__ == "__main__":
    fitted, sized, q = train()
    print(f"forecast model saved: fitted on {fitted} periods, range sized on {sized} (width {q:.2f})")
