"""HDFS_v1 pipeline:  python -m backend.data.hdfs_pipeline     (about 2 minutes)

The raw log is 1.5 GB / 11.2M lines, so it is STREAMED (never fully in memory).
Block-level tables come from loghub's preprocessed files and are cross-checked
against our own pass over the raw log.
Detectors learn from the first half of the blocks and are scored on the second half.
"""
import csv
import json
import time
from array import array
from collections import Counter, defaultdict
from datetime import datetime

import numpy as np
import pandas as pd

from . import config
from .analysis import scores
from .run_pipeline import _clean

SRC = config.ROOT / "data" / "external" / "HDFS_v1"
PRE = SRC / "preprocessed"
OUT = config.ROOT / "data" / "processed" / "hdfs"
DASH = OUT / "dashboard"
EVENTS = [f"E{i}" for i in range(1, 30)]
WRITE_EXC = ["E7", "E8", "E10", "E12", "E14"]
# problem events charted over time (E4 is left out on purpose: it is noise, see insights)
PROBLEM = ["E7", "E8", "E10", "E12", "E13", "E14", "E17", "E20", "E27", "E28", "E29"]

NAMES = {
    "E1": "Block already exists", "E2": "Checksum verified", "E3": "Block served to a reader",
    "E4": "Exception while serving a read", "E5": "Receiving block", "E6": "Received block copy (re-replication)",
    "E7": "Write exception", "E8": "Write responder interrupted", "E9": "Block received", "E10": "Write responder exception",
    "E11": "Write responder finished", "E12": "Exception writing to mirror", "E13": "Empty packet received",
    "E14": "Exception receiving block", "E15": "Block file offset changed", "E16": "Copy transmitted to another node",
    "E17": "Copy transfer failed", "E18": "Copy transfer started", "E19": "Block reopened",
    "E20": "Delete error: block not found", "E21": "Block file deleted", "E22": "Block allocated", "E23": "Delete requested",
    "E24": "Dropped from replication queue", "E25": "Extra copy requested", "E26": "Copy registered with NameNode",
    "E27": "Duplicate copy reported", "E28": "Orphan copy reported (file gone)", "E29": "Replication timed out",
}
# (key, name, plain explanation, suggested next check)
MODES = [
    ("write_exception", "Write exception", "A DataNode threw an exception while the block was being written.", "Check network timeouts between the DataNodes in the write pipeline."),
    ("write_incomplete", "Write never finished", "The block was allocated but fewer than 3 copies were confirmed, and no exception was logged.", "Alert when 3 copies are not confirmed in time; look at the client or DataNode that went quiet."),
    ("delete_error", "Delete error", "A DataNode was told to delete a block it no longer had.", "NameNode and DataNode disagree about what is stored: compare block reports."),
    ("stale_replica", "Duplicate or orphan copy", "A DataNode reported a copy the NameNode did not expect.", "Look for late block reports or files deleted during a write."),
    ("empty_packet", "Empty packet", "DataNodes received empty packets during the write.", "Check the writing client."),
    ("re_replication", "Extra re-replication", "The block had to be copied again to other nodes.", "Check for a slow or overloaded DataNode. Healthy blocks do this sometimes too."),
    ("unexplained", "No clear log signal", "Labelled as failed, but its event counts match none of the patterns above.", "Needs sequence or timing models."),
]


def classify(s):
    """Raw line -> loghub event id. Checked against loghub's own counts in validation."""
    if b"addStoredBlock" in s:
        return "E26" if b"blockMap" in s else "E27" if b"Redundant" in s else "E28"
    if b"Receiving block" in s: return "E5"
    if b"PacketResponder" in s and b"dfs.DataNode$PacketResponder: Received" not in s:
        return "E11" if b"terminating" in s else "E8" if b" for block " in s and b"Interrupted" in s else "E10"
    if b"Received block" in s: return "E6" if b" src:" in s else "E9"
    if b"Deleting block" in s: return "E21"
    if b"invalidSet" in s: return "E23"
    if b"allocateBlock" in s: return "E22"
    if b"Served block" in s: return "E3"
    if b"exception while serving" in s: return "E4"
    if b"Verification succeeded" in s: return "E2"
    if b"Transmitted block" in s: return "E16"
    if b"Starting thread to transfer" in s: return "E18"
    if b"to replicate" in s: return "E25"
    if b"Unexpected error trying to delete" in s: return "E20"
    if b"writeBlock" in s: return "E7"
    if b"empty packet" in s: return "E13"
    if b"Exception in receiveBlock" in s: return "E14"
    if b"Changing block file offset" in s: return "E15"
    if b"Exception writing block" in s: return "E12"
    if b"Failed to transfer" in s: return "E17"
    if b"PendingReplicationMonitor" in s: return "E29"
    if b"already existing block" in s: return "E1"
    if b"Reopen Block" in s: return "E19"
    if b"neededReplications" in s: return "E24"
    return None


def stream(fail_ids):
    """One pass over HDFS.log -> per-minute counters, per-node counters, sampled lines."""
    ev_min, lvl, comp, unmatched, n = defaultdict(Counter), Counter(), Counter(), [], 0
    alloc, alloc_fail = Counter(), Counter()
    node_all, node_fail, keep, back, prev = Counter(), Counter(), [], 0, b""
    with open(SRC / "HDFS.log", "rb", buffering=1 << 22) as fh:
        for s in fh:
            n += 1
            e = classify(s)
            stamp = s[:13]
            if stamp < prev:
                back += 1
            prev = stamp
            minute = s[:11]
            ev_min[minute][e] += 1
            p = s.split(b" ", 5)
            lvl[p[3]] += 1
            comp[p[4]] += 1
            i = s.find(b"blk_")
            blk = None
            if i >= 0:
                j = i + 5
                end = len(s)
                while j < end and 48 <= s[j] <= 57:
                    j += 1
                blk = s[i:j]
            bad = blk in fail_ids
            if e == "E22":
                alloc[minute] += 1
                if bad:
                    alloc_fail[minute] += 1
            elif e == "E5":
                k = s.rfind(b"dest: /")
                ip = s[k + 7:].split(b":", 1)[0]
                node_all[ip] += 1
                if bad:
                    node_fail[ip] += 1
            if e is None and len(unmatched) < 5:
                unmatched.append(s.decode("utf8", "replace").strip()[:200])
            if bad or n % 100 == 0:      # explorer keeps every failed-block line + a 1% sample of the rest
                keep.append((stamp, p[3], p[4], e, blk, p[5] if len(p) > 5 else b"", bad))
    return dict(n=n, ev_min=ev_min, lvl=lvl, comp=comp, unmatched=unmatched, alloc=alloc, alloc_fail=alloc_fail,
                node_all=node_all, node_fail=node_fail, keep=keep, back=back)


def read_traces():
    """Timing per block: seconds until 3 copies are received; until the first problem event; total."""
    alarm = set(PROBLEM)
    write, first_bad, total = array("d"), array("d"), array("d")
    csv.field_size_limit(10 ** 8)
    with open(PRE / "Event_traces.csv", newline="") as fh:
        for r in csv.DictReader(fh):
            feats = r["Features"].strip("[]").split(",")
            gaps = r["TimeInterval"].strip("[]")
            gaps = [float(x) for x in gaps.split(",")] if gaps else []
            t, got, w, b = 0.0, 0, np.nan, np.nan
            for k, f in enumerate(feats):
                if k and k - 1 < len(gaps):
                    t += gaps[k - 1]
                f = f.strip()
                if f == "E9":
                    got += 1
                    if got == 3:
                        w = t
                if b != b and f in alarm:
                    b = t
            write.append(w)
            first_bad.append(b)
            total.append(t)
    return np.array(write), np.array(first_bad), np.array(total)


def dump(name, obj):
    DASH.mkdir(parents=True, exist_ok=True)
    (DASH / f"{name}.json").write_text(json.dumps(_clean(obj)), encoding="utf-8")


def main():
    t0 = time.time()

    def step(msg):
        print(f"  [{time.time() - t0:5.1f}s] {msg}", flush=True)

    print("LogPulse pipeline - HDFS_v1")
    m = pd.read_csv(PRE / "Event_occurrence_matrix.csv", dtype={"Type": "string", **{e: "int32" for e in EVENTS}})
    lab = pd.read_csv(PRE / "anomaly_label.csv").set_index("BlockId")["Label"]
    y = m["Label"].eq("Fail").to_numpy()
    X = m[EVENTS]
    step(f"{len(m):,} blocks, {y.sum():,} failed")
    m["write_s"], m["first_bad_s"], m["total_s"] = read_traces()
    step("read block timings")
    S = stream({b.encode() for b in m.loc[y, "BlockId"]})
    step(f"streamed {S['n']:,} raw lines")

    # ---- failure patterns (each block gets the first one that applies)
    flags = {
        "write_exception": X[WRITE_EXC].sum(axis=1).gt(0), "write_incomplete": X["E9"].lt(3),
        "delete_error": X["E20"].gt(0), "stale_replica": X[["E27", "E28"]].sum(axis=1).gt(0),
        "empty_packet": X["E13"].gt(0), "re_replication": X[["E6", "E16", "E18", "E25"]].sum(axis=1).gt(0),
    }
    mode = np.full(len(m), "unexplained", dtype=object)
    for k in reversed(list(flags)):
        mode[flags[k].to_numpy()] = k
    m["mode"] = mode
    modes = []
    for k, name, why, action in MODES:
        sel = mode == k
        nf, nn = int((sel & y).sum()), int((sel & ~y).sum())
        modes.append({"key": k, "name": name, "why": why, "action": action, "failed": nf, "healthy": nn,
                      "share": nf / y.sum(), "risk": None if k == "unexplained" else nf / max(nf + nn, 1),
                      "examples": m.loc[sel & y, "BlockId"].head(6).tolist()})

    # ---- per-event risk
    ntot = S["n"]
    raw_counts = Counter()
    for c in S["ev_min"].values():
        raw_counts.update(c)
    tpl = pd.read_csv(PRE / "HDFS.log_templates.csv").set_index("EventId")["EventTemplate"]
    events = [{"id": e, "name": NAMES[e], "template": tpl[e].replace("[*]", " <*> ").strip(), "lines": int(raw_counts[e]),
               "blocks": int(X[e].gt(0).sum()), "pct_healthy": float(X.loc[~y, e].gt(0).mean()),
               "pct_failed": float(X.loc[y, e].gt(0).mean()), "risk": float(y[X[e].gt(0).to_numpy()].mean())} for e in EVENTS]

    # ---- detectors: learn on first half, score on second half
    h = len(m) // 2
    seen = X.iloc[:h].gt(0); rare = [e for e in EVENTS if seen[e].sum() >= 5 and y[:h][seen[e].to_numpy()].mean() >= 0.5]
    d_rare = X[rare].gt(0).any(axis=1).to_numpy()
    typical = int(X["E9"].iloc[:h].mode()[0])
    d_inc = X["E9"].lt(typical).to_numpy()
    det = [("all_normal", "Call every block healthy", "The do-nothing baseline", np.zeros(len(m), bool)),
           ("incomplete", "Fewer than 3 copies confirmed", f"A typical block confirms {typical} copies", d_inc),
           ("rare", "Risky event seen", "Any event where at least half of first-half blocks failed", d_rare),
           ("both", "Risky event OR missing copies", "The two rules above combined", d_rare | d_inc)]
    detectors = [{"key": k, "name": n, "how": w, **scores(y[h:], p[h:])} for k, n, w, p in det]
    best = detectors[-1]

    # ---- how early
    ok = m.loc[~y, "write_s"].dropna()
    w = {"p50": float(ok.median()), "p99": float(ok.quantile(.99)), "p999": float(ok.quantile(.999)), "max": float(ok.max())}
    fb = m.loc[y & m["first_bad_s"].notna()]
    lead = {"n": len(fb), "to_first_signal_p50": float(fb["first_bad_s"].median()),
            "n_incomplete": int((y & d_inc).sum()), "healthy_write": w}

    # ---- timeline (10-minute buckets)
    by_time = {datetime.strptime(k.decode(), "%y%m%d %H%M"): (k, c) for k, c in S["ev_min"].items()}
    mins = pd.DataFrame([{
        "t": t, "lines": sum(c.values()), "problems": sum(c[e] for e in PROBLEM), "read_exc": c["E4"],
        "write_exc": sum(c[e] for e in WRITE_EXC), "delete_err": c["E20"], "deletes": c["E21"] + c["E23"],
        "blocks": S["alloc"][k], "failed_blocks": S["alloc_fail"][k]} for t, (k, c) in by_time.items()]).sort_values("t")
    tl = mins.set_index("t").resample("10min").sum()
    # rate, not count: a busy period is only an anomaly if problems grow faster than traffic
    tl["rate"] = (tl["problems"] / tl["lines"] * 1e4).where(tl["lines"] >= 5000)
    med = float(tl["rate"].median())
    sc = max(1.4826 * float((tl["rate"] - med).abs().median()), 1.0)
    tl["score"] = (tl["rate"] - med) / sc
    tl["flag"] = tl["score"] > 6
    spikes = []
    f = tl[tl["flag"]]
    for _, g in f.groupby((f.index.to_series().diff() > pd.Timedelta("20min")).cumsum()):
        a, b = g.index[0], g.index[-1] + pd.Timedelta("10min")
        c = Counter()
        for t, (_, v) in by_time.items():
            if a <= t < b:
                c.update({e: v[e] for e in PROBLEM if v[e]})
        spikes.append({"start": a, "end": b, "problems": int(g["problems"].sum()), "score": float(g["score"].max()),
                       "lines": int(g["lines"].sum()), "events": [{"id": e, "name": NAMES[e], "n": v} for e, v in c.most_common(3)]})
    # are the busiest periods also the problem periods?
    busy = tl["lines"] >= tl["lines"].quantile(.9)
    busy_stats = {"n_busy": int(busy.sum()), "busy_flagged": int((busy & tl["flag"]).sum()), "n_flagged": int(tl["flag"].sum())}
    hourly = tl[["blocks", "failed_blocks"]].resample("1h").sum()
    hourly["rate"] = hourly["failed_blocks"] / hourly["blocks"].where(hourly["blocks"] >= 500)
    hourly = hourly.reset_index()

    # ---- DataNodes
    nodes = pd.DataFrame([{"node": k.decode(), "writes": v, "failed": S["node_fail"][k]} for k, v in S["node_all"].items()])
    nodes = nodes[nodes["writes"] >= 500]
    nodes["rate"] = nodes["failed"] / nodes["writes"]
    nodes = nodes.sort_values("rate", ascending=False)

    # ---- tables for the explorer / team
    kl = pd.DataFrame(S["keep"], columns=["timestamp", "level", "component", "event", "block", "message", "failed"])
    S["keep"] = None
    for c in ["level", "component", "block", "message"]:
        kl[c] = kl[c].map(lambda b: b.decode("utf8", "replace").strip() if b else None)
    kl["component"] = kl["component"].str.rstrip(":")
    kl["timestamp"] = pd.to_datetime(kl["timestamp"].map(lambda b: b.decode()), format="%y%m%d %H%M%S")
    OUT.mkdir(parents=True, exist_ok=True)
    kl.to_parquet(OUT / "lines_explorer.parquet", index=False)
    m.to_parquet(OUT / "blocks.parquet", index=False)
    step(f"analysis done, {len(kl):,} explorer lines saved")

    # ---- validation
    def ck(name, exp, got, good, why):
        return {"check": name, "expected": str(exp), "actual": str(got), "status": "pass" if good else "warn", "why": why}
    nalloc = sum(S["alloc"].values())
    diff = {e: int(raw_counts[e] - X[e].sum()) for e in EVENTS if raw_counts[e] != X[e].sum()}
    agree = (m["BlockId"].map(lab).eq("Anomaly").to_numpy() == y)
    checks = [
        ck("Raw log lines", "11,175,629", f"{ntot:,}", ntot == 11_175_629, "Matches the count loghub publishes."),
        ck("Lines matching no known event", 0, f"{raw_counts[None]:,}", raw_counts[None] == 0, "Lines that fit none of loghub's 29 event types."),
        ck("Event counts: our parser vs loghub's block table", "29 of 29 equal", f"{29 - len(diff)} of 29 equal", not diff,
           f"Two independent counts. Differences: {diff}" if diff else "Two independent counts of every event type agree exactly."),
        ck("Blocks", "575,061", f"{len(m):,}", len(m) == 575_061, "Matches the published block count."),
        ck("Failed blocks", "16,838", f"{y.sum():,}", y.sum() == 16_838, "Matches the published anomaly count."),
        ck("Block table labels match anomaly_label.csv", "100%", f"{agree.mean():.2%}", bool(agree.all()), "Both label files agree."),
        ck("'Block allocated' lines in the raw log", f"{len(m):,}", f"{nalloc:,}", nalloc == len(m), "Exactly one allocation per block."),
        ck("Duplicate block rows", 0, int(m["BlockId"].duplicated().sum()), not m["BlockId"].duplicated().any(), "Each block is counted once."),
        ck("Lines out of time order", 0, f"{S['back']:,}", S["back"] == 0, "The timeline relies on time order."),
    ]

    # ---- export
    dump("overview", {"lines": ntot, "blocks": len(m), "failed": int(y.sum()), "nodes": len(S["node_all"]), "start": mins["t"].min(), "end": mins["t"].max(),
                      "hours": (mins["t"].max() - mins["t"].min()).total_seconds() / 3600, "levels": {k.decode(): v for k, v in S["lvl"].items()},
                      "components": [{"name": k.decode().rstrip(":"), "lines": v} for k, v in S["comp"].most_common(9)],
                      "n_events": sum(x["lines"] > 0 for x in events)})
    dump("timeline", {"rows": tl.reset_index().to_dict("records"), "spikes": spikes, "hourly": hourly.to_dict("records"),
                      "median": med, "scale": sc, "busy": busy_stats})
    dump("events", {"events": events})
    dump("failures", {"modes": modes, "detectors": detectors, "lead": lead, "test_blocks": len(m) - h,
                      "test_failed": int(y[h:].sum()), "rare_events": rare})
    dump("nodes", {"nodes": nodes.to_dict("records"), "overall": float(nodes["failed"].sum() / nodes["writes"].sum())})
    dump("quality", {"checks": checks, "unmatched": S["unmatched"]})
    e4 = events[3]
    inc = next(x for x in modes if x["key"] == "write_incomplete")
    top = max(modes, key=lambda x: x["failed"])
    n_warn = S["lvl"][b"WARN"]
    avg = nodes["failed"].sum() / nodes["writes"].sum()
    hot = nodes[nodes["rate"] > 3 * avg]
    big, big_t = tl.loc[tl["lines"].idxmax()], tl["lines"].idxmax()
    worst, worst_t = tl.loc[tl["score"].idxmax()], tl["score"].idxmax()
    usual = tl.loc[tl["lines"] >= 5000, "lines"].median()
    dump("insights", {"insights": [
        {"title": f"{len(hot)} storage servers stand out", "metric": f"up to {hot['rate'].max():.0%}", "page": "nodes",
         "detail": f"On these servers, {hot['rate'].min():.0%} to {hot['rate'].max():.0%} of block writes belong to blocks that failed. The average is {avg:.1%}. They are {len(hot)} of {len(S['node_all'])} servers."},
        {"title": "Two rules catch every failure in the test half", "metric": f"{best['tp']:,} of {best['tp'] + best['fn']:,}", "page": "anomalies",
         "detail": f"Flag a block if it logs a risky event or confirms fewer than 3 copies. {best['precision']:.0%} of alarms were real. The rules see a block's whole history, so this is detection, not yet prediction."},
        {"title": "The biggest spike was harmless", "metric": f"{big['lines'] / usual:.1f}x traffic", "page": "explore",
         "detail": f"{big['lines']:,.0f} lines in 10 minutes at {big_t:%H:%M} on 10 Nov, and {big['deletes'] / big['lines']:.0%} were routine deletes. The real anomaly came at {worst_t:%H:%M}, with {worst['problems']:,.0f} problem events in just {worst['lines']:,.0f} lines."},
        {"title": "The most common warning is a false alarm", "metric": f"{e4['lines'] / n_warn:.0%} of warnings", "page": "explore",
         "detail": f"'Exception while serving' appears in {e4['pct_healthy']:.1%} of healthy blocks but only {e4['pct_failed']:.1%} of failed ones. Alerting on it would mostly flag healthy blocks."},
        {"title": "Some blocks fail without logging an error", "metric": f"{inc['failed']:,} blocks", "page": "anomalies",
         "detail": f"They start writing, then go quiet. The clue is what is missing: all {int((~y).sum()):,} healthy blocks confirmed exactly 3 received copies."},
        {"title": f"Top failure type: {top['name'].lower()}", "metric": f"{top['share']:.0%} of failures", "page": "anomalies",
         "detail": f"{top['why']} This happened to {top['failed']:,} failed blocks and only {top['healthy']:,} healthy ones."},
    ]})
    from . import clusters      # imported here: clusters reads this module's names
    per_min = pd.DataFrame.from_dict({t: S["ev_min"][k] for t, (k, _) in by_time.items()}, orient="index")
    clusters.build(per_min.reindex(columns=EVENTS).fillna(0).sort_index(), m)
    step("wrote outputs")
    for c in checks:
        print("   ", c["status"].upper(), c["check"], "|", c["actual"], "|", c["why"] if c["status"] != "pass" else "")
    for x in modes:
        print("   ", x["name"], x["failed"], "failed /", x["healthy"], "healthy")
    for x in detectors:
        print("   ", x["name"], {k: round(x[k], 3) for k in ["tp", "fp", "fn", "precision", "recall", "f1", "accuracy"]})
    for s in spikes:
        print("    spike", s["start"], "-", s["end"], s["problems"], f"score {s['score']:.0f}", [(x["id"], x["n"]) for x in s["events"]])


if __name__ == "__main__":
    main()
