"""How many problems in the next 5 minutes? Five forecasters, each with calibrated ranges.

    python -m backend.models.forecast       (needs live.db and history.json)

  no change   next 5 minutes = last 5 minutes
  today       what followed similar moments in the past (what the agent used before CatBoost)
  Hawkes      recent problems make more problems likely, with the effect fading over time
  CatBoost    learns the change from the last six counts and the write traffic
  Chronos     a pretrained forecaster (amazon/chronos-bolt-small), no training here

Ranges use split conformal prediction: measure each forecaster's errors on a stretch it was not
fitted on, then size its range so that the stated share of real values falls inside.

Time order: fit on the first half of the past, calibrate on the next quarter, then score on the
last quarter of the past AND on the live replay. The live system uses the CatBoost one (backend/live/forecaster.py).
Needs:  pip install chronos-forecasting
"""
import json
import sqlite3
import warnings

import numpy as np
import torch
from catboost import CatBoostRegressor
from scipy.optimize import minimize

from backend import config
from backend.live import detector as D
from backend.live.engine import ENGINE
from backend.live.forecaster import KINDS, LAGS, features

OUT = config.HDFS_AGENT_OUT
LEVELS = (0.6, 0.9)
MEMORY = 12


def series():
    """Counts per 5 minutes for the whole log read so far: the past from history.json, then the replay."""
    history = json.loads((OUT / "history.json").read_text())
    ENGINE.run_until("2008-11-11 11:17:00")
    db = sqlite3.connect(f"file:{(config.HDFS_OUT / 'live.db').as_posix()}?mode=ro", uri=True)
    new = {}
    for minute, n in db.execute("select minute,new_blocks from minutes"):
        b = D.calendar.timegm(D.time.strptime(minute, "%Y-%m-%d %H:%M:%S")) // 300
        new[b] = new.get(b, 0) + n
    first, split, end = min(new), ENGINE.start_time // 300, ENGINE.clock // 300       # bins [first, end)
    y = {}
    for k in KINDS:
        a = np.zeros(end - first)
        for b, v in history["series_5min"].get(k, {}).items():
            a[int(b) - first] += v
        for s in ENGINE.by_kind.get(k, []):
            if s["t"] // 300 < end:
                a[s["t"] // 300 - first] += 1
        y[k] = a
    return y, np.array([new.get(b, 0) for b in range(first, end)], float), split - first, (ENGINE.start_time + 900) // 300 + 1 - first


def excitation(y, i, beta):
    past = y[max(0, i - MEMORY):i][::-1]
    return float((past * (1 - beta) * beta ** np.arange(len(past))).sum())


def fit_hawkes(y, traffic, rows):
    """lambda = mu * traffic + alpha * (fading sum of recent counts), fitted by Poisson likelihood."""
    def loss(p):
        mu, alpha, beta = p
        lam = np.array([mu * traffic[i - 1] / 1000 + alpha * excitation(y, i, beta) for i in rows]) + 1e-6
        return float((lam - y[rows] * np.log(lam)).sum())
    best = min((minimize(loss, start, bounds=[(0, 200), (0, 2), (0, 0.98)]) for start in [(1, .5, .3), (5, .9, .1), (1, .9, .8)]), key=lambda r: r.fun)
    return best.x


def lags(y, traffic, i, kind):
    return features([y[i - j] for j in range(1, LAGS + 1)], traffic[i - 1], kind)


def main():
    warnings.filterwarnings("ignore")
    from chronos import BaseChronosPipeline
    chronos = BaseChronosPipeline.from_pretrained("amazon/chronos-bolt-small", device_map="cpu")
    y, traffic, split, replay_from = series()

    parts = {"fit": [], "calibrate": [], "past": [], "replay": []}        # (kind, bin) pairs
    seen_from = {}
    for k in KINDS:
        seen_from[k] = int(np.argmax(y[k] > 0))                           # the early model only starts partway through
        past = [i for i in range(max(seen_from[k] + LAGS, 1), split) if traffic[i - 1] >= 500]
        a, b = len(past) // 2, 3 * len(past) // 4
        parts["fit"] += [(k, i) for i in past[:a]]
        parts["calibrate"] += [(k, i) for i in past[a:b]]
        parts["past"] += [(k, i) for i in past[b:]]
        parts["replay"] += [(k, i) for i in range(replay_from, len(y[k]))]
    # like the product, only forecast once there is something to forecast
    for name in ("calibrate", "past", "replay"):
        parts[name] = [(k, i) for k, i in parts[name] if y[k][i - 1] >= D.MIN_COUNT]

    hawkes = {k: fit_hawkes(y[k], traffic, np.array([i for kk, i in parts["fit"] if kk == k])) for k in KINDS}
    boost = CatBoostRegressor(iterations=300, depth=4, learning_rate=0.03, loss_function="MAE", random_seed=1, verbose=0, allow_writing_files=False)
    boost.fit([lags(y[k], traffic, i, k) for k, i in parts["fit"]], [y[k][i] - y[k][i - 1] for k, i in parts["fit"]])
    pool = {k: [(i, y[k][i], y[k][i + 1]) for kk, i in parts["fit"] + parts["calibrate"] if kk == k and i + 1 < split] for k in KINDS}
    # for the ranges, today's method may only look at the fitting stretch when judging the calibration stretch

    def ratios(k, i):
        return [after / v for _, v, after in pool[k] if v >= max(D.MIN_COUNT, 0.4 * y[k][i - 1])]

    def today(k, i, q=0.5):
        r = ratios(k, i)
        return y[k][i - 1] * (float(np.quantile(r, q)) if len(r) >= 5 else 1.0)

    def foundation(rows):
        context = [torch.tensor(y[k][max(seen_from[k], i - 128):i], dtype=torch.float32) for k, i in rows]
        q, _ = chronos.predict_quantiles(context, prediction_length=1, quantile_levels=[0.5])
        return np.maximum(q[:, 0, 0].numpy(), 0)

    methods = {
        "no change": lambda rows: np.array([y[k][i - 1] for k, i in rows]),
        "today": lambda rows: np.array([today(k, i) for k, i in rows]),
        "Hawkes": lambda rows: np.array([hawkes[k][0] * traffic[i - 1] / 1000 + hawkes[k][1] * excitation(y[k], i, hawkes[k][2]) for k, i in rows]),
        "CatBoost": lambda rows: np.maximum([y[k][i - 1] for k, i in rows] + boost.predict([lags(y[k], traffic, i, k) for k, i in rows]), 0),
        "Chronos": foundation,
    }
    real = {name: np.array([y[k][i] for k, i in parts[name]]) for name in ("calibrate", "past", "replay")}
    report = {"points": {name: len(v) for name, v in real.items()}, "hawkes": {k: {"base": round(float(p[0]), 2), "excite": round(float(p[1]), 2), "memory": round(float(p[2]), 2)} for k, p in hawkes.items()}, "methods": {}}
    rng = np.random.default_rng(0)
    errors = {}
    print(f"  forecasts scored: {len(real['past'])} on the past, {len(real['replay'])} on the replay (calibrated on {len(real['calibrate'])})")
    for name, predict in methods.items():
        guess = {p: predict(parts[p]) for p in real}
        spread = np.abs(real["calibrate"] - guess["calibrate"]) / np.sqrt(guess["calibrate"] + 1)
        row = {}
        for p in ("past", "replay"):
            errors[name, p] = np.abs(guess[p] - real[p])
            r = {"typical_error": round(float(errors[name, p].mean()), 2)}
            if name != "no change":
                gain = errors["no change", p] - errors[name, p]
                means = [rng.choice(gain, len(gain)).mean() for _ in range(4000)]
                r["better_than_no_change"] = [round(float(np.quantile(means, q)), 2) for q in (0.025, 0.975)]
            for level in LEVELS:
                q = np.quantile(spread, min(1.0, np.ceil((len(spread) + 1) * level) / len(spread)), method="higher")
                half = q * np.sqrt(guess[p] + 1)
                lo, hi = np.round(np.maximum(guess[p] - half, 0)), np.round(guess[p] + half)
                r[f"range_{int(level * 100)}"] = {"inside": round(float(((real[p] >= lo) & (real[p] <= hi)).mean()), 3), "width": round(float(np.median(hi - lo)), 1)}
            row[p] = r
        report["methods"][name] = row

    # the range the agent shows today (not conformal): the middle 60% or 90% of past ratios
    for p in ("past", "replay"):
        for level in LEVELS:
            lo = np.round([today(k, i, (1 - level) / 2) for k, i in parts[p]])
            hi = np.round([today(k, i, (1 + level) / 2) for k, i in parts[p]])
            report["methods"]["today"][p][f"own_range_{int(level * 100)}"] = {"inside": round(float(((real[p] >= lo) & (real[p] <= hi)).mean()), 3), "width": round(float(np.median(hi - lo)), 1)}

    for p in ("past", "replay"):
        print(f"\n  {p}:")
        for name, row in report["methods"].items():
            r = row[p]
            extra = f"  vs no change {r['better_than_no_change']}" if "better_than_no_change" in r else ""
            own = f"   | own 60% range: {r['own_range_60']}  own 90%: {r['own_range_90']}" if "own_range_60" in r else ""
            print(f"    {name:10s} error {r['typical_error']:6.2f}{extra}\n               60% range: {r['range_60']}   90% range: {r['range_90']}{own}")
    print("\n  Hawkes:", report["hawkes"])
    (OUT / "forecast.json").write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
