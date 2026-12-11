"""Clustering for the HDFS dashboard:  python -m backend.data.clusters     (about 1 minute)

Two k-means runs, neither of which sees a label:
  phases  10-minute windows grouped by their mix of messages -> what the cluster was doing
  groups  failed blocks grouped by which messages they logged -> kinds of failure
loghub's failure types and our hand-written patterns are used only to compare afterwards.
"""
import json

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import adjusted_rand_score, silhouette_score

from . import config
from .hdfs_pipeline import DASH, EVENTS, MODES, NAMES, OUT, dump

MIN_LINES = 5000          # quieter windows are left unlabelled (same limit as the spike rule)
MAX_PHASES = 8
MAX_GROUPS = 15           # the score keeps rising with more groups, so we stop where a table stays readable
# which messages tell us what a phase is about
FAMILIES = [("writing", "Writing new blocks", ["E5", "E22", "E26", "E11", "E9"]),
            ("reading", "Serving reads", ["E3", "E4", "E2"]),
            ("cleanup", "Cleaning up old files", ["E21", "E23"])]


def phases(minutes):
    """minutes: one row per minute, one column per event id."""
    w = minutes.resample("10min").sum()
    w = w[w.sum(axis=1) >= MIN_LINES]
    share = w.div(w.sum(axis=1), axis=0)
    X = np.sqrt(share.to_numpy())
    runs = {k: KMeans(k, n_init=20, random_state=0).fit_predict(X) for k in range(2, MAX_PHASES + 1)}
    scores = {k: silhouette_score(X, lab) for k, lab in runs.items()}
    k = max(scores, key=scores.get)
    names = {}
    for g in range(k):
        mix = share[runs[k] == g].mean()
        key, name, ids = max(FAMILIES, key=lambda f: mix.reindex(f[2]).sum())
        names[g] = (key, name, float(mix.reindex(ids).sum()))
    kinds = []
    for key, name, _ in FAMILIES:
        mine = [g for g in names if names[g][0] == key]
        if mine:
            sel = np.isin(runs[k], mine)
            ids = next(f[2] for f in FAMILIES if f[0] == key)
            kinds.append({"key": key, "name": name, "windows": int(sel.sum()),
                          "share": float(share[sel].reindex(columns=ids).sum(axis=1).mean())})
    rows = [{"t": t.isoformat(), "key": names[g][0]} for t, g in zip(w.index, runs[k])]
    return {"k": k, "silhouette": float(scores[k]), "kinds": kinds, "windows": rows}


def failure_groups(blocks):
    y = blocks["Label"].eq("Fail").to_numpy()
    seen = blocks[EVENTS].gt(0)
    X = seen[y].to_numpy(float)
    healthy = seen[~y].mean()
    sample = np.random.default_rng(0).choice(len(X), min(4000, len(X)), replace=False)
    runs = {k: KMeans(k, n_init=10, random_state=0).fit_predict(X) for k in range(3, MAX_GROUPS + 1)}
    k = max(runs, key=lambda k: silhouette_score(X[sample], runs[k][sample]))
    lab = runs[k]
    mode = blocks["mode"][y].to_numpy()
    kind = blocks["Type"][y].astype(str).to_numpy()
    title = {key: name for key, name, *_ in MODES}
    groups = []
    for g in range(k):
        sel = lab == g
        inside = pd.Series(X[sel].mean(axis=0), index=EVENTS)
        # messages most of this group logged and healthy blocks usually do not
        marks = inside[(inside >= 0.9) & (healthy < 0.5)]
        marks = marks.sort_index(key=lambda s: healthy.reindex(s)).index[:3]
        top = pd.Series(mode[sel]).value_counts()
        groups.append({"blocks": int(sel.sum()), "events": [NAMES[e] for e in marks],
                       "rule": title[top.index[0]], "rule_share": float(top.iloc[0] / sel.sum()),
                       "examples": blocks["BlockId"][y][sel].head(3).tolist()})
    groups.sort(key=lambda g: -g["blocks"])
    return {"k": k, "n_rules": int(pd.Series(mode).nunique()), "groups": groups,
            "match_clusters": float(adjusted_rand_score(kind, lab)),
            "match_rules": float(adjusted_rand_score(kind, mode))}


def build(minutes, blocks):
    out = {"phases": phases(minutes), "failures": failure_groups(blocks)}
    dump("clusters", out)
    return out


def main():
    minutes = pd.read_parquet(OUT / "agent" / "minute_events.parquet")
    minutes.index = pd.to_datetime(minutes.index)
    build(minutes, pd.read_parquet(OUT / "blocks.parquet"))
    print((DASH / "clusters.json").read_text(encoding="utf-8")[:300])


if __name__ == "__main__":
    main()
