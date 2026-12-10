"""Learn what is usual, from the part of the log BEFORE the replay:   python -m backend.live.learn   (about 4 minutes)

Writes baseline.json (usual levels, early-model threshold, replay start) and history.json (past episodes,
used by the agents as precedents). Run after backend.live.prepare and hdfs_prepare.
"""
import csv
import json
import time
from collections import Counter, defaultdict

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier

from backend import config

from . import detector as D

OUT = config.HDFS_AGENT_OUT
EARLY_S = D.EARLY_S


def early_rows(start, stop):
    """Early-model features for rows start..stop of the block list (same as hdfs_prepare)."""
    csv.field_size_limit(10 ** 8)
    X, y = [], []
    with open(config.HDFS_PREPROCESSED / "Event_traces.csv", newline="") as fh:
        for n, r in enumerate(csv.DictReader(fh)):
            if n < start:
                continue
            if n >= stop:
                break
            e = np.array([int(x.strip()[1:]) for x in r["Features"].strip("[]").split(",")])
            gaps = r["TimeInterval"].strip("[]")
            t = np.concatenate([[0.0], np.cumsum([float(v) for v in gaps.split(",")])]) if gaps else np.zeros(1)
            k = min(len(e), len(t))
            e, t = e[:k], t[:k]
            c = t[e == 9]
            X.append(np.append(np.bincount(e[t <= EARLY_S], minlength=30)[1:30], c[2] if len(c) >= 3 and c[2] <= EARLY_S else -1))
            y.append(r["Label"] == "Fail")
    return np.array(X, "float32"), np.array(y, int)


def threshold(model, n):
    from backend.agents.log_analysis.hdfs_prepare import best_threshold
    X, y = early_rows(int(.6 * n), int(.8 * n))
    return float(best_threshold(model.predict_proba(X)[:, 1], y))


def main():
    t0 = time.time()
    test = pd.read_parquet(OUT / "test_blocks.parquet", columns=["BlockId", "alloc"])
    n = int(len(test) / 0.2)
    model = CatBoostClassifier()
    model.load_model(str(OUT / "catboost_early.cbm"))
    cut = threshold(model, 575_061)
    print(f"  early-model threshold {cut:.4f}  ({time.time() - t0:.0f}s)")

    # run the same detector over the past: collect 5-minute counts. The model only counts where it was not trained.
    val_start = None
    tests = {b.encode() for b in test["BlockId"].head(2000)}
    val_first = pd.read_parquet(config.HDFS_BLOCKS, columns=["BlockId"])["BlockId"].iat[int(.6 * 575_061)].encode()
    d = D.Detector(model=None)
    counts, new = defaultdict(Counter), Counter()
    cleanups, pos, start_offset, last = [], 0, None, 0
    d.model = None
    with open(config.HDFS_LOG, "rb", buffering=1 << 22) as fh:
        for s in fh:
            blk = D.block_id(s)
            if start_offset is None and blk in tests:
                start_offset = pos
                break
            if val_start is None and blk == val_first:
                val_start = D.epoch(s[:13])
                d.model, d.threshold = model, cut
            pos += len(s)
            d.feed(s)
            if d.now - last >= 10:
                last = d.now
                sig, an = d.tick()
                for x in sig:
                    counts[x["kind"]][x["t"] // 300] += 1
                cleanups += [{"t": d.now, "folder": a["folder"]} for a in an if a["kind"] == "mass_cleanup"]
                new[d.now // 300] = max(new[d.now // 300], len(d.new_blocks))
    print(f"  past read: {d.lines:,} lines, replay starts at byte {start_offset}  ({time.time() - t0:.0f}s)")

    baseline = {}
    for k in D.TITLES:
        w = [x for x in new if new[x] >= 500 and (k != "predicted_failure" or x * 300 >= val_start + 300)]
        rate = np.array([counts[k][x] / new[x] * 1000 for x in w])
        baseline[k] = {"median_per_1000": float(np.median(rate)), "p99_per_1000": float(np.quantile(rate, .99)), "max_per_1000": float(rate.max()), "periods": len(w)}
        print(f"    {k:18s} median {baseline[k]['median_per_1000']:.2f}  p99 {baseline[k]['p99_per_1000']:.2f}  periods {len(w)}")

    # past episodes: runs of 5-minute periods above the limit
    det = D.Detector(baseline)
    episodes = []
    for k in D.TITLES:
        cur = None
        for x in sorted(counts[k]):
            b = baseline[k]
            lim = D.MIN_COUNT if b["median_per_1000"] == 0 else max(D.MIN_COUNT, b["p99_per_1000"] * max(new[x], 500) / 1000)
            if counts[k][x] < lim:
                continue
            if cur and x * 300 - cur["end"] <= D.CLOSE_AFTER:
                cur["end"], cur["blocks"], cur["peak_5min"] = (x + 1) * 300, cur["blocks"] + counts[k][x], max(cur["peak_5min"], counts[k][x])
            else:
                cur = {"kind": k, "start": x * 300, "end": (x + 1) * 300, "blocks": counts[k][x], "peak_5min": counts[k][x]}
                episodes.append(cur)
    after = []
    for c in cleanups:       # did delete errors follow within 15 minutes?
        errs = sum(v for x, v in counts["delete_error"].items() if c["t"] - 300 <= x * 300 <= c["t"] + 900)
        after.append({"time": D.text(c["t"]), "folder": c["folder"], "delete_errors_next_15_min": errs})
        print("    cleanup", after[-1])
    for e in episodes:
        e["minutes"] = round((e["end"] - e["start"]) / 60)
        e["start"], e["end"] = D.text(e["start"]), D.text(e["end"])
        print("    past episode", e)
    series = {k: {str(x): v for x, v in counts[k].items()} for k in counts}
    (OUT / "history.json").write_text(json.dumps({"episodes": episodes, "cleanups": after, "series_5min": series, "new_blocks": {str(k): v for k, v in new.items()}}))
    (OUT / "baseline.json").write_text(json.dumps({"kinds": baseline, "early_threshold": cut, "start_offset": start_offset, "learned_until": D.text(d.now)}, indent=1))
    from . import forecaster
    forecaster.train()
    print(f"  done ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
