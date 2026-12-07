"""One-time preparation for the HDFS agent (about 3 minutes):

    python -m backend.agents.log_analysis.hdfs_prepare

1. Trains the two models on the block table (CatBoost and Isolation Forest, from the team's
   hdfs_full_eval.py): first 60% of blocks train, next 20% pick the threshold, last 20% test.
2. Streams the raw log once and keeps what the agent needs for the TEST blocks only, so the
   agent never replays anything its model was trained on.

Columns Type, mode and first_bad_s are not used: they only exist because of the labels.

3. Also trains the EARLY model: the same CatBoost, but it only sees what each block logged in
   its first EARLY_S seconds, so it can warn before a block's story is over.
"""
import csv
import json
import time
from collections import Counter

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

from backend.data import hdfs_pipeline as H
from backend.data.analysis import scores

OUT = H.OUT / "agent"
PROBLEMS = {"E7", "E8", "E10", "E12", "E13", "E14", "E17", "E20", "E27", "E28", "E29"}
TRAIN, VALID = 0.6, 0.8
EARLY_S = 60


def early_features():
    """Event counts in the first EARLY_S seconds of each block, plus when 3 copies arrived (-1 = not yet)."""
    csv.field_size_limit(10 ** 8)
    ids, rows = [], []
    with open(H.PRE / "Event_traces.csv", newline="") as fh:
        for r in csv.DictReader(fh):
            e = np.array([int(x.strip()[1:]) for x in r["Features"].strip("[]").split(",")])
            gaps = r["TimeInterval"].strip("[]")
            t = np.concatenate([[0.0], np.cumsum([float(x) for x in gaps.split(",")])]) if gaps else np.zeros(1)
            n = min(len(e), len(t))
            e, t = e[:n], t[:n]
            seen = e[t <= EARLY_S]
            copies = t[e == 9]
            done = copies[2] if len(copies) >= 3 and copies[2] <= EARLY_S else -1
            rows.append(np.append(np.bincount(seen, minlength=30)[1:30], done))
            ids.append(r["BlockId"])
    return ids, np.array(rows, float)


def catboost(Xtr, ytr, Xva, yva):
    model = CatBoostClassifier(iterations=800, depth=6, learning_rate=0.05, class_weights=[1.0, (ytr == 0).sum() / max((ytr == 1).sum(), 1)],
                               eval_metric="AUC", random_seed=42, verbose=0, allow_writing_files=False, thread_count=-1)
    model.fit(Xtr, ytr, eval_set=(Xva, yva), early_stopping_rounds=100, use_best_model=True)
    return model, best_threshold(model.predict_proba(Xva)[:, 1], yva)


def features(b):
    X = b[[c for c in b.columns if c.startswith("E") and c[1:].isdigit()]].astype(float).copy()
    X["write_s"] = b["write_s"].fillna(-1)
    X["write_missing"] = b["write_s"].isna().astype(int)
    X["total_s"] = b["total_s"].fillna(-1)
    return np.log1p(X.clip(lower=0))


def best_threshold(score, y):
    cuts = np.unique(np.quantile(score, np.linspace(0.5, 0.9995, 400)))
    return cuts[int(np.argmax([scores(y, score >= t)["f1"] for t in cuts]))]


def train(b):
    X, y = features(b), b["Label"].eq("Fail").to_numpy().astype(int)
    i1, i2 = int(TRAIN * len(b)), int(VALID * len(b))
    Xtr, Xva, Xte, ytr, yva, yte = X.iloc[:i1], X.iloc[i1:i2], X.iloc[i2:], y[:i1], y[i1:i2], y[i2:]

    scaler = StandardScaler().fit(Xtr[ytr == 0])
    iso = IsolationForest(n_estimators=300, random_state=42, n_jobs=-1).fit(scaler.transform(Xtr[ytr == 0]))
    iso_va, iso_te = (-iso.decision_function(scaler.transform(Xva))), (-iso.decision_function(scaler.transform(Xte)))
    iso_flag = iso_te >= best_threshold(iso_va, yva)

    cb, cut = catboost(Xtr, ytr, Xva, yva)
    cb_flag = cb.predict_proba(Xte)[:, 1] >= cut

    ids, E = early_features()
    assert ids == b["BlockId"].tolist(), "block order differs between the two files"
    early, early_cut = catboost(E[:i1], ytr, E[i1:i2], yva)
    early_flag = early.predict_proba(E[i2:])[:, 1] >= early_cut

    OUT.mkdir(parents=True, exist_ok=True)
    early.save_model(str(OUT / "catboost_early.cbm"))
    cb.save_model(str(OUT / "catboost.cbm"))
    importance = sorted(zip(X.columns, cb.feature_importances_), key=lambda p: -p[1])[:6]
    metrics = {"test_blocks": int(len(yte)), "test_failed": int(yte.sum()),
               "early_seconds": EARLY_S, "early": scores(yte, early_flag),
               "catboost": scores(yte, cb_flag), "isolation_forest": scores(yte, iso_flag),
               "top_features": [[f, round(float(v), 1)] for f, v in importance]}
    healthy = b.iloc[:i2].loc[b["Label"].iloc[:i2].eq("Success"), "write_s"].dropna()
    metrics["stall_after_s"] = float(healthy.quantile(0.999))        # from training data only
    test = b.iloc[i2:][["BlockId", "Label"]].assign(model_flag=cb_flag, early_flag=early_flag)
    return metrics, test


def main():
    t0 = time.time()

    def step(m):
        print(f"  [{time.time() - t0:5.1f}s] {m}", flush=True)

    b = pd.read_parquet(H.OUT / "blocks.parquet")
    metrics, test = train(b)
    for name in ["early", "catboost", "isolation_forest"]:
        m = metrics[name]
        step(f"{name}: accuracy {m['accuracy']:.4f} precision {m['precision']:.3f} recall {m['recall']:.3f} F1 {m['f1']:.3f} caught {m['tp']} false alarms {m['fp']}")

    wanted = {x.encode() for x in test["BlockId"]}
    alloc, third, got = {}, {}, Counter()
    keep, minutes, started = [], Counter(), False
    with open(H.SRC / "HDFS.log", "rb", buffering=1 << 22) as fh:
        for s in fh:
            i = s.find(b"blk_")
            j = i + 5
            while i >= 0 and j < len(s) and 48 <= s[j] <= 57:
                j += 1
            blk = s[i:j] if i >= 0 else None
            mine = blk in wanted
            started = started or mine
            if started:
                minutes[s[:11]] += 1
            if not mine:
                continue
            e = H.classify(s)
            if e == "E9":
                got[blk] += 1
                if got[blk] == 3:
                    third[blk] = s[:13]
            if e == "E22":
                alloc[blk] = s[:13]
            if e in PROBLEMS or e in ("E22", "E5"):
                p = s.split(b" ", 5)
                keep.append((blk, s[:13], p[3], e, p[5], s[s.rfind(b"dest: /") + 7:].split(b":", 1)[0] if e == "E5" else b""))
    step(f"streamed the log: {len(keep):,} lines kept for {len(alloc):,} test blocks")

    def when(series):
        return pd.to_datetime(series.map(lambda v: v.decode() if isinstance(v, bytes) else v), format="%y%m%d %H%M%S")

    lines = pd.DataFrame(keep, columns=["block", "time", "level", "event", "message", "server"])
    for c in ["block", "level", "message", "server"]:
        lines[c] = lines[c].map(lambda v: v.decode("utf8", "replace").strip())
    lines["time"] = when(lines["time"])
    lines.to_parquet(OUT / "lines.parquet", index=False)

    test["alloc"] = when(test["BlockId"].map(lambda x: alloc.get(x.encode())))
    test["third_copy"] = when(test["BlockId"].map(lambda x: third.get(x.encode())))
    test.to_parquet(OUT / "test_blocks.parquet", index=False)

    metrics["start"] = str(test["alloc"].min())
    vol = sorted((pd.to_datetime(k.decode(), format="%y%m%d %H%M"), v) for k, v in minutes.items())
    series = pd.Series(dict(vol)).resample("5min").sum()
    metrics["end"] = str(vol[-1][0] + pd.Timedelta(minutes=1))
    metrics["log_lines"] = int(series.sum())
    (OUT / "volume.json").write_text(json.dumps([{"t": str(t)[:19], "lines": int(v)} for t, v in series.items()]))
    (OUT / "models.json").write_text(json.dumps(metrics, indent=1))
    step(f"done. test period {metrics['start']} to {metrics['end']}, stall alarm after {metrics['stall_after_s']:.0f}s")


if __name__ == "__main__":
    main()
