"""Does knowing what is going on AROUND a block help predict its failure early?

    python -m backend.models.context       (needs live.db)

Adds to the early CatBoost model what was known 60 seconds after a block was created:
its servers' recent problems and load, problems in the same job and folder, delete traffic
in the folder, and problems across the cluster. The block's own later lines are never used.

Same split and threshold rule as every other model here. The live system does not use this.
"""
import json
import sqlite3
import time

import numpy as np
import pandas as pd

from backend import config
from backend.agents.log_analysis.hdfs_prepare import EARLY_S, TRAIN, VALID, catboost, early_features
from backend.data.analysis import scores

OUT = config.HDFS_AGENT_OUT
KINDS = ["write_error", "delete_error", "unexpected_copy", "empty_packet", "copy_failed"]


def seconds(column):
    return (pd.to_datetime(column) - pd.Timestamp("1970-01-01")).dt.total_seconds().to_numpy().astype(np.int64)


def timeline(frame, key):
    """{key: sorted times}, to count quickly what happened in a window."""
    return {k: np.sort(v.to_numpy()) for k, v in frame.groupby(key)["t"]}


def between(index, key, lo, hi):
    a = index.get(key)
    return 0 if a is None else int(np.searchsorted(a, hi, "right") - np.searchsorted(a, lo, "left"))


def context(ids):
    db = sqlite3.connect(f"file:{(config.HDFS_OUT / 'live.db').as_posix()}?mode=ro", uri=True)
    blocks = pd.read_sql("select id,block,created,folder,job from blocks", db)
    copies = pd.read_sql("select block_id,server,t from copies", db)
    problems = pd.read_sql("select block_id,kind,t from problems", db)
    deletes = pd.read_sql("select minute t,folder,n from deletes", db)
    blocks["created"], copies["t"], problems["t"], deletes["t"] = seconds(blocks.created), seconds(copies.t), seconds(problems.t), seconds(deletes.t)

    meta = problems.merge(blocks[["id", "folder", "job"]], left_on="block_id", right_on="id", how="left")
    # a problem counts against every server that already held a copy of that block
    on_server = problems.merge(copies.rename(columns={"t": "copied"}), on="block_id")
    on_server = on_server[on_server.copied <= on_server.t].drop_duplicates(["block_id", "server", "t", "kind"])
    server_all, server_kind, load = timeline(on_server, "server"), timeline(on_server, ["server", "kind"]), timeline(copies, "server")
    job, folder, cluster = timeline(meta, "job"), timeline(meta, "folder"), timeline(meta, "kind")
    job_blocks = timeline(blocks.rename(columns={"created": "t"}), "job")
    dels = {f: (g.t.to_numpy(), np.concatenate([[0], np.cumsum(g.n.to_numpy())])) for f, g in deletes.sort_values("t").groupby("folder")}

    mine_copies = {k: list(zip(v.server, v.t)) for k, v in copies.groupby("block_id")}
    mine_problems = {k: v.to_numpy() for k, v in problems.groupby("block_id")["t"]}
    info = {r.block: r for r in blocks.itertuples()}

    names = ["servers", "server_problems_max", "server_problems_sum", "server_problems_hour", "server_load_max"] + [f"server_{k}" for k in KINDS] + \
            ["job_problems", "job_blocks", "folder_problems", "folder_deletes_15m"] + [f"cluster_{k}" for k in KINDS]
    X = np.zeros((len(ids), len(names)), np.float32)
    for n, block in enumerate(ids):
        r = info.get(block)
        if r is None:
            continue
        held = mine_copies.get(r.id, [])
        start = min([r.created] + [t for _, t in held])
        now = start + EARLY_S
        servers = {s for s, t in held if t <= now}
        own = mine_problems.get(r.id, np.empty(0))
        own10, own60 = int(((own >= now - 600) & (own <= now)).sum()), int(((own >= now - 3600) & (own <= now)).sum())
        recent = [max(0, between(server_all, s, now - 600, now) - own10) for s in servers]
        row = [len(servers), max(recent, default=0), sum(recent),
               max((max(0, between(server_all, s, now - 3600, now) - own60) for s in servers), default=0),
               max((between(load, s, now - 300, now) for s in servers), default=0)]
        row += [max((between(server_kind, (s, k), now - 600, now) for s in servers), default=0) for k in KINDS]
        row += [max(0, between(job, r.job, 0, now) - int((own <= now).sum())), between(job_blocks, r.job, 0, now),
                max(0, between(folder, r.folder, now - 600, now) - own10)]
        d = dels.get(r.folder)
        if d is None:
            row.append(0)
        else:                      # only whole minutes that had finished by `now`
            t, total = d
            row.append(total[np.searchsorted(t, now - 60, "right")] - total[np.searchsorted(t, now - 960, "right")])
        row += [between(cluster, k, now - 300, now) for k in KINDS]
        X[n] = row
    return X, names


def later_events(ids, missed):
    """What the failures that nobody catches go on to log after the first 60 seconds."""
    db = sqlite3.connect(f"file:{(config.HDFS_OUT / 'live.db').as_posix()}?mode=ro", uri=True)
    db.execute("create temp table m(block text primary key)")
    db.executemany("insert into m values(?)", [(ids[i],) for i in missed])
    rows = db.execute("""select p.kind, count(distinct b.block), min((julianday(p.t)-julianday(b.created))*86400)
                         from m join blocks b on b.block=m.block join problems p on p.block_id=b.id
                         where (julianday(p.t)-julianday(b.created))*86400 > ? group by 1 order by 2 desc""", (EARLY_S,)).fetchall()
    return {kind: n for kind, n, _ in rows}


def main(seeds=(42, 1, 2)):
    t0 = time.time()
    b = pd.read_parquet(config.HDFS_BLOCKS, columns=["BlockId", "Label"])
    y = b.Label.eq("Fail").to_numpy().astype(int)
    ids, E = early_features()
    assert ids == b.BlockId.tolist(), "block order differs between the two files"
    C, names = context(ids)
    print(f"  [{time.time() - t0:5.0f}s] context built: {C.shape[1]} features", flush=True)
    i1, i2 = int(TRAIN * len(y)), int(VALID * len(y))
    tr, va, te = slice(0, i1), slice(i1, i2), slice(i2, len(y))

    report, flags = {"features": names}, {}
    for name, X in [("block_only", E), ("context_only", C), ("block_and_context", np.hstack([E, C]))]:
        runs = []
        for seed in seeds:
            model, cut = catboost(X[tr], y[tr], X[va], y[va]) if seed == 42 else seeded(X[tr], y[tr], X[va], y[va], seed)
            flag = model.predict_proba(X[te])[:, 1] >= cut
            runs.append((scores(y[te], flag), flag, model))
        f1s = [r[0]["f1"] for r in runs]
        m, flag, model = sorted(runs, key=lambda r: r[0]["f1"])[len(runs) // 2]
        flags[name] = flag
        report[name] = {**m, "f1_runs": [round(v, 4) for v in f1s]}
        print(f"  [{time.time() - t0:5.0f}s] {name:18s} precision {m['precision']:.3f}  recall {m['recall']:.3f}  F1 {m['f1']:.3f}  caught {m['tp']}  false alarms {m['fp']}  (F1 {min(f1s):.3f} to {max(f1s):.3f})", flush=True)
        if name == "block_and_context":
            names_all = [f"E{i}" for i in range(1, 30)] + ["third_copy_s"] + names
            top = sorted(zip(names_all, model.feature_importances_), key=lambda p: -p[1])[:10]
            report["top_features"] = [[f, round(float(v), 1)] for f, v in top]
            print("  top features:", report["top_features"])

    missed = np.flatnonzero((y[te] == 1) & ~flags["block_only"]) + i2
    report["missed_by_block_only"] = len(missed)
    report["of_those_context_catches"] = int(flags["block_and_context"][missed - i2].sum())
    report["of_those_later_log"] = later_events(ids, missed)
    print(f"  missed with block only: {len(missed)}, context catches {report['of_those_context_catches']} of them")
    print("  what the missed ones log later:", report["of_those_later_log"])
    (OUT / "context.json").write_text(json.dumps(report, indent=1))


def seeded(Xtr, ytr, Xva, yva, seed):
    """The same model with another random seed, to see how much the result moves."""
    from catboost import CatBoostClassifier
    from backend.agents.log_analysis.hdfs_prepare import best_threshold
    model = CatBoostClassifier(iterations=800, depth=6, learning_rate=0.05, class_weights=[1.0, (ytr == 0).sum() / max((ytr == 1).sum(), 1)],
                               eval_metric="AUC", random_seed=seed, verbose=0, allow_writing_files=False, thread_count=-1)
    model.fit(Xtr, ytr, eval_set=(Xva, yva), early_stopping_rounds=100, use_best_model=True)
    return model, best_threshold(model.predict_proba(Xva)[:, 1], yva)


if __name__ == "__main__":
    main()
