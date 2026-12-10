"""When a folder's mass cleanup starts, which of its blocks will fail to delete?

    python -m backend.models.cleanup       (needs live.db)

A cleanup = 3,000 or more delete requests in one minute for one folder. At that moment every block
in the folder is scored, using only what was logged BEFORE the cleanup's first delete request.
The answer is "yes" if the block logs a delete error in the next 30 minutes.

Learns from the cleanups before the live replay, tests on the cleanups inside it. The last
cleanups before the replay set the cut-off. The live system does not use this.
"""
import json
import sqlite3
import time

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier
from sklearn.metrics import average_precision_score

from backend import config
from backend.agents.log_analysis.hdfs_prepare import best_threshold
from backend.data.analysis import scores
from backend.live.detector import CLEANUP

OUT = config.HDFS_AGENT_OUT
REPLAY = pd.Timestamp("2008-11-11 07:42:33")      # nothing from here on is used for training
HORIZON = pd.Timedelta("30min")
KINDS = ["write_error", "delete_error", "unexpected_copy", "empty_packet", "copy_failed"]


def cleanups(deletes):
    """(first delete request, folder) of every mass cleanup."""
    found = []
    for folder, g in deletes[deletes.n >= CLEANUP].groupby("folder"):
        last = None
        for minute in g.minute.sort_values():
            if last is None or minute - last > pd.Timedelta("15min"):
                ramp = deletes[(deletes.folder == folder) & (deletes.minute <= minute) & (deletes.minute >= minute - pd.Timedelta("10min")) & (deletes.n >= 100)]
                found.append((ramp.minute.min(), folder))
            last = minute
    return sorted(found)


def load():
    db = sqlite3.connect(f"file:{(config.HDFS_OUT / 'live.db').as_posix()}?mode=ro", uri=True)
    blocks = pd.read_sql("select id,block,created,third_copy,folder,job from blocks", db, parse_dates=["created", "third_copy"])
    deletes = pd.read_sql("select minute,folder,n from deletes", db, parse_dates=["minute"])
    folders = {f for _, f in cleanups(deletes)}
    blocks = blocks[blocks.folder.isin(folders)]
    copies = pd.read_sql("select block_id,server,t from copies", db, parse_dates=["t"])
    problems = pd.read_sql("select block_id,kind,t from problems", db, parse_dates=["t"])
    return blocks, deletes, copies, problems


def facts(start, folder, earlier, blocks, copies, problems):
    """One row per block in the folder, as it looked just before `start`."""
    b = blocks[(blocks.folder == folder) & (blocks.created < start)].set_index("id")
    c = copies[(copies.t < start) & copies.block_id.isin(b.index)]
    p = problems[problems.t < start]
    mine = p[p.block_id.isin(b.index)]
    per = c.groupby("block_id").agg(copies=("server", "size"), servers=("server", "nunique"), last_copy=("t", "max"))
    X = pd.DataFrame(index=b.index)
    X["age_min"] = (start - b.created).dt.total_seconds() / 60
    X["third_copy_s"] = (b.third_copy.where(b.third_copy < start) - b.created).dt.total_seconds().fillna(-1)
    X["copies"] = per.copies.reindex(b.index).fillna(0)
    X["servers"] = per.servers.reindex(b.index).fillna(0)
    X["last_copy_after_min"] = ((per.last_copy - b.created.reindex(per.index)).dt.total_seconds() / 60).reindex(b.index).fillna(-1)
    for kind in KINDS:
        X[f"own_{kind}"] = mine[mine.kind == kind].groupby("block_id").size().reindex(b.index).fillna(0)
    # how often each server has failed a delete before
    bad = p[p.kind == "delete_error"].merge(copies[copies.t < start], on="block_id", suffixes=("", "_copy")).drop_duplicates(["block_id", "server"])
    per_server = bad.groupby("server").size()
    risk = c.assign(r=c.server.map(per_server).fillna(0)).groupby("block_id").r.agg(["max", "mean"])
    X["server_delete_errors_max"] = risk["max"].reindex(b.index).fillna(0)
    X["server_delete_errors_mean"] = risk["mean"].reindex(b.index).fillna(0)
    before = [t for t, f in earlier if f == folder and t < start]
    X["folder_cleanups_before"] = len(before)
    X["minutes_since_last_cleanup"] = (start - max(before)).total_seconds() / 60 if before else -1
    X["folder_blocks"] = len(b)
    X["cleanups_at_same_time"] = sum(abs((t - start).total_seconds()) <= 120 for t, _ in earlier if t <= start) - 1
    after = problems[(problems.kind == "delete_error") & (problems.t >= start) & (problems.t < start + HORIZON)]
    return X.astype(np.float32), b.index.isin(after.block_id).astype(int)


def main(seeds=(1, 2, 3)):
    t0 = time.time()
    blocks, deletes, copies, problems = load()
    waves = cleanups(deletes)
    data = []
    for start, folder in waves:
        X, y = facts(start, folder, waves, blocks, copies, problems)
        data.append({"start": start, "folder": folder, "X": X, "y": y})
    before = [d for d in data if d["start"] + HORIZON <= REPLAY]
    test = [d for d in data if d["start"] >= REPLAY]
    valid, train = before[-6:], before[:-6]
    print(f"  [{time.time() - t0:5.0f}s] folder cleanups: {len(train)} to learn from, {len(valid)} to set the cut-off, {len(test)} to test", flush=True)

    def stack(part):
        return pd.concat([d["X"] for d in part], ignore_index=True), np.concatenate([d["y"] for d in part])

    Xtr, ytr = stack(train)
    Xva, yva = stack(valid)
    Xte, yte = stack(test)
    print(f"  failed deletes / blocks scored: train {ytr.sum():,}/{len(ytr):,}  cut-off {yva.sum():,}/{len(yva):,}  test {yte.sum():,}/{len(yte):,}")

    def measure(valid_score, test_score):
        cut = best_threshold(valid_score, yva)
        flag = test_score >= cut
        if valid_score.dtype.kind in "iu" or set(np.unique(valid_score)) <= {0.0, 1.0}:
            flag = test_score > 0
        m = scores(yte, flag)
        m["average_precision"] = round(float(average_precision_score(yte, test_score)), 4)
        # of the failures in each cleanup, how many are in the 2,000 blocks ranked most risky?
        top, at = [], 0
        for d in test:
            s = test_score[at:at + len(d["y"])]
            at += len(d["y"])
            order = np.argsort(-s, kind="stable")[:2000]
            top.append((int(d["y"][order].sum()), int(d["y"].sum())))
        m["in_top_2000"] = top
        return m

    def show(name, m):
        print(f"  {name:34s} precision {m['precision']:.3f}  recall {m['recall']:.3f}  F1 {m['f1']:.3f}  avg precision {m['average_precision']:.3f}  top 2000 per cleanup: {' '.join(f'{a}/{b}' for a, b in m['in_top_2000'])}", flush=True)

    report = {"cleanups": {"train": len(train), "cut_off": len(valid), "test": len(test)}, "test_blocks": int(len(yte)), "test_failed": int(yte.sum()),
              "test_cleanups": [[str(d["start"]), d["folder"], int(d["y"].sum())] for d in test]}

    # one-line rules to beat
    for name, column, limit in [("rule: copied more than 3 times", "copies", 3), ("rule: sent to more than 3 servers", "servers", 3)]:
        report[name] = measure((Xva[column] > limit).to_numpy().astype(float), (Xte[column] > limit).to_numpy().astype(float))
        show(name, report[name])

    runs = []
    for seed in seeds:
        model = CatBoostClassifier(iterations=600, depth=5, learning_rate=0.05, eval_metric="PRAUC", random_seed=seed, verbose=0, allow_writing_files=False)
        model.fit(Xtr, ytr, eval_set=(Xva, yva), early_stopping_rounds=100, use_best_model=True)
        runs.append((measure(model.predict_proba(Xva)[:, 1], model.predict_proba(Xte)[:, 1]), model))
    aps = [m["average_precision"] for m, _ in runs]
    m, model = sorted(runs, key=lambda r: r[0]["average_precision"])[len(runs) // 2]
    report["model"] = {**m, "average_precision_runs": aps}
    show("model (CatBoost, all facts)", m)
    top = sorted(zip(Xtr.columns, model.feature_importances_), key=lambda p: -p[1])[:8]
    report["top_features"] = [[f, round(float(v), 1)] for f, v in top]
    print(f"  average precision over {len(seeds)} runs: {min(aps):.3f} to {max(aps):.3f}   (guessing at random would be {yte.mean():.3f})")
    print("  what the model uses:", report["top_features"])
    (OUT / "cleanup.json").write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
