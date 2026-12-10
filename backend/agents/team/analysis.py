"""The real work behind the agents: statistics, models and rules. No chat AI in this file.

Every function takes as_of (log seconds) and uses only what was known by then.
Every function returns {"say": one plain sentence, "data": compact facts for the AI, "card": what people see}.
"""
import calendar
import json
import time
from collections import Counter
from functools import lru_cache

import numpy as np
from scipy import stats

from backend import config
from backend.live import detector as D
from backend.live import forecaster
from backend.live.engine import ENGINE, connect, level

from . import memory, runbook

T = D.TITLES


def clock(sec):
    return D.text(sec)[11:16]


@lru_cache(maxsize=1)
def history():
    return json.loads((config.HDFS_AGENT_OUT / "history.json").read_text())


@lru_cache(maxsize=1)
def early_precision():
    return json.loads((config.HDFS_AGENT_OUT / "models.json").read_text())["early"]["precision"]


def out(say, data, card):
    return {"say": say, "data": data, "card": card}


def nothing(say):
    return out(say, {"result": say}, {"type": "note", "title": "Nothing found", "text": say})


def get(incident_id, as_of):
    """The incident by id, else the latest one known at as_of."""
    if incident_id:
        i = ENGINE.incident(incident_id)
        return i if i and i["opened"] <= as_of else None
    known = [x for x in ENGINE.incidents if x["opened"] <= as_of]
    return known[-1] if known else None


def seen(as_of, kind=None, since=None):
    src = ENGINE.by_kind.get(kind, []) if kind else ENGINE.signals
    return [x for x in src if x["t"] <= as_of and (since is None or x["t"] >= since)]


def cases(i, as_of):
    """Signals of an incident per problem type, and the main type."""
    sig = {k: [x for x in v if x["t"] <= as_of] for k, v in ENGINE.incident_signals(i, as_of).items()}
    sig = {k: v for k, v in sig.items() if v}
    return sig, (max(sig, key=lambda k: len(sig[k])) if sig else None)


def ro():
    db = connect()
    db.execute("pragma temp_store=memory")
    return db


def use_ids(db, blocks):
    db.execute("create temp table if not exists c(id integer primary key)")
    db.execute("delete from c")
    for n in range(0, len(blocks), 500):
        part = blocks[n:n + 500]
        db.execute(f"insert or ignore into c select id from blocks where block in ({','.join('?' * len(part))})", part)


# ==================================================================== LOG ANALYSIS
def detect_anomalies(as_of, minutes=5):
    """Label every problem type as normal or anomaly, against the cluster's own history."""
    minutes = max(5, min(int(minutes), 60))
    base = ENGINE.det.baseline
    new = ro().execute("select count(*) from blocks where created>? and created<=?", (D.text(as_of - minutes * 60), D.text(as_of))).fetchone()[0]
    rows = []
    for k in T:
        if k == "mass_cleanup":
            continue
        n = len(seen(as_of, k, as_of - minutes * 60))
        b = base.get(k, {"median_per_1000": 0, "p99_per_1000": 0})
        floor = D.MIN_COUNT * minutes / 5
        limit = floor if b["median_per_1000"] == 0 else max(floor, b["p99_per_1000"] * max(new, 100 * minutes) / 1000)
        rows.append({"problem": T[k], "count": n, "usual": round(b["median_per_1000"] * new / 1000), "alert_above": round(limit), "label": "anomaly" if n >= limit else "normal"})
    rows.sort(key=lambda r: (r["label"] != "anomaly", -r["count"]))
    bad = [r for r in rows if r["label"] == "anomaly"]
    say = (f"{' and '.join(r['problem'] for r in bad)} {'is' if len(bad) == 1 else 'are'} above the usual level." if bad
           else f"Everything in the last {minutes} minutes is at its usual level.")
    shown = [r for r in rows if r["count"]]
    return out(say, {"window_minutes": minutes, "new_pieces": new, "problems": shown},
               {"type": "table", "title": f"Problem levels, last {minutes} minutes", "columns": ["Problem", "Now", "Usual", "Alert above", "Label"],
                "rows": [[r["problem"], r["count"], r["usual"], r["alert_above"], r["label"]] for r in shown]})


def _shape(message):
    return "".join("#" if ch.isdigit() else ch for ch in message).replace("blk_-", "blk_")


SERVICES = {"dfs.DataNode$DataXceiver": "data server, receiving", "dfs.DataNode$BlockReceiver": "data server, writing", "dfs.DataNode$PacketResponder": "data server, confirming",
            "dfs.FSDataset": "data server, disk storage", "dfs.FSNamesystem": "manager", "dfs.PendingReplicationBlocks$PendingReplicationMonitor": "manager, copy queue"}


def context(as_of, sig):
    """Which services reported the problems, and how many servers hold the affected pieces."""
    used = Counter(x.get("service") for v in sig.values() for x in v if x.get("service"))
    db = ro()
    use_ids(db, list({x["block"] for v in sig.values() for x in v}))
    held = db.execute("select server,count(distinct block_id) from copies where block_id in c and t<=? group by 1 order by 2 desc", (D.text(as_of),)).fetchall()
    total = db.execute("select count(*) from c").fetchone()[0] or 1
    most = f"{held[0][0]}, holding {100 * held[0][1] / total:.1f}% of the affected pieces" if held else "unknown"
    return [f"{SERVICES.get(s, s)} ({s.split('.')[-1].split('$')[-1]})" for s, _ in used.most_common(3)] or ["our own detector"], len(held), most


def describe_incident(as_of, incident_id=None):
    i = get(incident_id, as_of)
    if not i:
        return nothing("No such incident is known at this time.")
    sig, main = cases(i, as_of)
    if not main:
        c = i["cleanups"][-1]
        return out(f"A mass cleanup of {c['folder']} started at {clock(c['t'])}; no problem has followed yet.",
                   {"incident": i["id"], "label": "warning", "folders": [x["folder"] for x in i["cleanups"]], "started": clock(c["t"])},
                   {"type": "stats", "title": "What happened", "items": [["Folder", c["folder"]], ["Started", clock(c["t"])], ["Problems so far", 0]]})
    common = Counter(_shape(x["message"]) for x in sig[main]).most_common(1)[0][0]
    example = next(x["message"] for x in sig[main] if _shape(x["message"]) == common)
    k = i["kinds"][main]
    folder = Counter(ENGINE.folder_of(x["block"]) for x in sig[main]).most_common(1)[0][0]
    took_off = sig[main][min(D.MIN_COUNT, len(sig[main])) - 1]["t"]      # when the burst took off, not one stray line
    waves = [f"{c['folder']} was mass deleted from {D.text(c['start'])[11:]}, {int(took_off - c['start'])} seconds before the errors took off"
             for c in ENGINE.cleanups if c["t"] <= as_of and c["folder"] == folder and 0 <= took_off - c["start"] <= 900]
    n = len({x["block"] for v in sig.values() for x in v})
    services, servers, most = context(as_of, sig)
    say = f"{n:,} file pieces: {T[main].lower()}, first seen at {clock(sig[main][0]['t'])}; usual is about {round(k['usual'])} in 5 minutes."
    return out(say, {"incident": i["id"], "title": i["title"], "pieces": n, "by_problem": {T[q]: len(v) for q, v in sig.items()},
                     "usual_per_5_min": round(k["usual"]), "first_seen": clock(sig[main][0]["t"]), "latest": clock(sig[main][-1]["t"]), "example_line": example, "main_folder": folder, "reported_by": services, "servers_holding_these_pieces": servers, "server_holding_the_most": most, "cleanup_of_this_folder": waves[-1] if waves else "none found in the 15 minutes before"},
               {"type": "logs", "title": f"Proof: {len(sig[main]):,} pieces with this problem",
                "lines": [{"time": D.text(x["t"])[11:], "text": x["message"]} for x in sig[main][:8]],
                "stats": [["Pieces", f"{n:,}"], ["Usual in 5 min", round(k["usual"])], ["First seen", clock(sig[main][0]["t"])], ["Reported by", services[0]], ["Servers involved", servers], ["Folder", folder]]})


def search_logs(as_of, text, start=None, end=None, limit=12):
    """Search the raw log between two times (HH:MM), never past as_of."""
    day = D.text(as_of)[:10]

    def at(h, default):
        return f"{day} {h.strip()[:5].zfill(5)}:00" if h else default
    lo = max(at(start, D.text(as_of - 600)), D.text(ENGINE.start_time)[:16] + ":00")
    hi = min(at(end, D.text(as_of)), D.text(as_of))
    if lo >= hi:
        return nothing(f"Nothing to search: the logs have only been read from {clock(ENGINE.start_time)} to {clock(as_of)}.")
    r = ro().execute("select offset from minutes where minute<=? order by minute desc limit 1", (lo,)).fetchone()
    needle, found, total, read, stamp, t = text.lower().encode(), [], 0, 0, b"", ""
    with open(config.HDFS_LOG, "rb", buffering=1 << 20) as fh:
        fh.seek(max(r[0] if r else 0, ENGINE.assets()[0]["start_offset"]))
        for s in fh:
            read += 1
            if s[:13] != stamp:
                stamp = s[:13]
                t = D.text(D.epoch(stamp))
                if t > hi:
                    break
            if read > 900_000:
                break
            if needle in s.lower():
                total += 1
                if len(found) < limit:
                    found.append({"time": t[11:], "text": s[14:].decode("utf8", "replace").strip()[:220]})
    say = f"{total:,} log lines mention '{text}' between {lo[11:16]} and {hi[11:16]}."
    if not total:
        return nothing(say)
    return out(say, {"matches": total, "lines": [f["time"] + " " + f["text"][:150] for f in found[:5]]}, {"type": "logs", "title": say, "lines": found})


def inspect_piece(as_of, block):
    """The story of one file piece."""
    db, block = ro(), block.strip()
    r = db.execute("select id,created,folder,third_copy from blocks where block=? and created<=?", (block, D.text(as_of))).fetchone()
    if not r:
        return nothing(f"No file piece called {block} is known yet.")
    copies = db.execute("select t,server from copies where block_id=? and t<=? order by t", (r[0], D.text(as_of))).fetchall()
    probs = [(D.text(x["t"]), x["message"]) for x in ENGINE.signals if x["block"] == block and x["t"] <= as_of]
    probs += db.execute("select t,message from problems where block_id=? and t<?", (r[0], D.text(ENGINE.start_time))).fetchall()
    items = [(r[1], f"Created in {r[2]}", False)] + [(t, f"Copy sent to server {s}", False) for t, s in copies] + [(t, m, True) for t, m in probs]
    if r[3] and r[3] <= D.text(as_of):
        items.append((r[3], "All 3 copies confirmed", False))
    say = f"Piece {block} has {len(probs)} recorded problems and was sent to {len({s for _, s in copies})} servers."
    return out(say, {"created": r[1], "folder": r[2], "servers": sorted({s for _, s in copies}), "problems": [m for _, m in probs]},
               {"type": "timeline", "title": f"Story of {block}", "items": [{"time": t[11:], "text": x, "bad": b} for t, x, b in sorted(items)]})


def list_incidents(as_of):
    rows = []
    for i in ENGINE.incidents:
        if i["opened"] <= as_of:
            sig, main = cases(i, as_of)
            title = i["title"] if main else "Mass cleanup started"
            rows.append({"id": i["id"], "title": title, "label": "anomaly" if main else "warning", "opened": D.text(i["opened"]), "pieces": len({x["block"] for v in sig.values() for x in v}),
                         "status": "open" if as_of - min(i["last"], as_of) <= D.CLOSE_AFTER else "closed"})
    if not rows:
        return nothing("No incidents so far. Everything is at its usual level.")
    return out(f"{len(rows)} incident{'s' if len(rows) > 1 else ''} so far; the latest is {rows[-1]['id']}: {rows[-1]['title']}.",
               {"incidents": [{"id": r["id"], "title": r["title"], "label": r["label"], "opened": r["opened"][11:16], "pieces": r["pieces"], "status": r["status"]} for r in rows[-8:]]},
               {"type": "table", "title": "Incidents so far", "columns": ["Id", "What", "Opened", "Pieces", "Status"], "rows": [[r["id"], r["title"], r["opened"][11:16], r["pieces"], r["status"]] for r in rows]})


# ==================================================================== CORRELATION
def find_common_factors(as_of, incident_id=None):
    """Case-control test: what do the affected pieces share, far more than similar healthy pieces do?"""
    i = get(incident_id, as_of)
    if not i:
        return nothing("No such incident is known at this time.")
    sig, main = cases(i, as_of)
    if not main:
        return nothing("No pieces are affected yet, so there is nothing to compare.")
    db, now = ro(), D.text(as_of)
    use_ids(db, list({x["block"] for x in sig[main]}))
    n = db.execute("select count(*) from c").fetchone()[0]
    folder, fn = db.execute("select folder,count(*) from blocks where id in c group by 1 order by 2 desc limit 1").fetchone()
    # controls: pieces of the same folder that do NOT have the problem
    db.execute("create temp table ctl(id integer primary key)")
    db.execute("insert into ctl select id from blocks where folder=? and created<=? and id not in c", (folder, now))
    m = db.execute("select count(*) from ctl").fetchone()[0]
    factors = []
    upto = D.text(sig[main][0]["t"] - 1) if main == "delete_error" else now
    servers = "select server,count(distinct block_id) from copies where block_id in {} and t<=? group by 1"
    k, q = dict(db.execute(servers.format("c"), (upto,))), dict(db.execute(servers.format("ctl"), (upto,)))

    def test(name, kk, qq, tests=1):
        p0 = (qq + 1) / (m + 1)
        lift = kk / n / p0
        if kk >= 3 and lift >= 2 and stats.binom.sf(kk - 1, n, min(p0, 1)) * tests < 0.001:
            factors.append({"factor": name, "affected_percent": round(100 * kk / n, 1), "healthy_percent": round(100 * p0, 1), "times_more": round(lift, 1), "pieces": kk})
    for s, kk in k.items():
        test(f"Server {s}", kk, q.get(s, 0), len(k))
    again = "select count(*) from (select block_id from copies where block_id in {} and t<=? group by 1 having count(*)>3)"
    if main != "predicted_failure":
        test("Had been copied again earlier", db.execute(again.format("c"), (upto,)).fetchone()[0], db.execute(again.format("ctl"), (upto,)).fetchone()[0])
    factors.sort(key=lambda f: -f["pieces"])
    wave = [c for c in ENGINE.cleanups if c["folder"] == folder and c["t"] <= as_of and abs(c["t"] - sig[main][0]["t"]) < 900]
    say = f"{100 * fn / n:.0f}% of the affected pieces are in {folder}" + (", the folder being deleted." if wave else ".")
    if factors:
        f = factors[0]
        say += f" {f['factor']}: {f['affected_percent']}% of affected pieces against {f['healthy_percent']}% of healthy ones."
    else:
        say += " No server or copying pattern stands out."
    return out(say, {"affected": n, "compared_with_healthy": m, "main_folder": folder, "main_folder_percent": round(100 * fn / n), "folder_being_deleted": bool(wave),
                     "factors": factors[:5], "servers_standing_out": [f["factor"][7:] for f in factors if f["factor"].startswith("Server")][:5]},
               {"type": "table", "title": f"What {n:,} affected pieces share (against {m:,} healthy ones)", "columns": ["Shared thing", "Affected", "Healthy", "Times more"],
                "rows": [[f"Folder {folder}", f"{100 * fn / n:.0f}%", "-", "being deleted" if wave else "-"]] + [[f["factor"], f"{f['affected_percent']}%", f"{f['healthy_percent']}%", f"{f['times_more']}x"] for f in factors[:6]]})


def link_events(as_of, incident_id=None):
    """Which other events hit the same pieces or the same folder, and which came first?"""
    i = get(incident_id, as_of)
    if not i:
        return nothing("No such incident is known at this time.")
    sig, main = cases(i, as_of)
    if not main:
        return nothing("No problem has followed the cleanup yet, so there is nothing to link.")
    start, links = sig[main][min(D.MIN_COUNT, len(sig[main])) - 1]["t"], []      # when the burst took off, not one stray line
    mine = {x["block"]: x["t"] for x in sig[main]}
    folders = Counter(ENGINE.folder_of(b) for b in mine)

    db = ro()
    everything = db.execute("select count(*) from blocks where created<=?", (D.text(as_of),)).fetchone()[0] or 1

    def check(k, chance, order):
        """The critic, in code: keep a link only if it did not come later AND it happens far more than by chance."""
        n, chance = len(mine), min(max(chance, 1 / everything), 1)
        lift = k / n / chance
        by_luck = not (k >= 3 and lift >= 2 and stats.binom.sf(k - 1, n, chance) < 0.001)
        # the early model reads a piece's first 60 seconds of events, so they cannot count as a separate finding about its warnings
        reads = main == "predicted_failure" and order != "after"
        verdict = "rejected: no more than chance" if by_luck else "rejected: came after" if order == "after" else "rejected: the early model reads it" if reads else "kept"
        return {"chance_percent": round(100 * chance, 1) if chance >= 0.001 else "under 0.1", "times_more": round(lift, 1), "check": verdict}
    for c in ENGINE.cleanups:
        share = folders.get(c["folder"], 0) / len(mine)
        if c["t"] <= as_of and -120 <= start - c["start"] <= 900 and share >= 0.05:
            order = "before" if c["start"] <= start else "after"
            holds = db.execute("select count(*) from blocks where folder=? and created<=?", (c["folder"], D.text(as_of))).fetchone()[0]
            links.append({"event": f"Mass cleanup of {c['folder']}", "time": D.text(c["start"])[11:], "order": order,
                          "gap_seconds": abs(int(start - c["start"])), "shared_percent": round(100 * share), "how": "same folder", **check(folders.get(c["folder"], 0), holds / everything, order)})
    for k in T:
        if k in (main, "mass_cleanup"):
            continue
        around = {x["block"]: x["t"] for x in seen(as_of, k, start - 3600)}
        hit = {b: t for b, t in around.items() if b in mine}
        if len(hit) >= 3 and len(hit) / len(mine) >= 0.05:
            g = float(np.median([mine[b] - t for b, t in hit.items()]))
            order = "before" if g > 0 else "after" if g < 0 else "same time"
            links.append({"event": T[k], "time": D.text(min(hit.values()))[11:], "order": order,
                          "gap_seconds": abs(int(g)), "shared_percent": round(100 * len(hit) / len(mine)), "how": "same pieces", **check(len(hit), len(around) / everything, order)})
    links.sort(key=lambda x: (x["check"] != "kept", -x["shared_percent"]))
    if not links:
        return nothing("No other event shares pieces or folders with this one. It looks isolated.")
    a = links[0]
    when = f" and came {a['gap_seconds']} seconds {a['order']}" if a["order"] != "same time" else ", at the same time"
    if a["check"] == "kept":
        say = f"{a['event']} is linked ({a['how']}, {a['shared_percent']}% shared against {a['chance_percent']}% by chance){when}."
    elif a["check"] == "rejected: the early model reads it":
        say = f"{a['event']} shows up in {a['shared_percent']}% of these pieces, but the early model reads it, so it is not a separate link."
    else:
        say = f"Other events overlap, but none passed the link check; the closest is {a['event'].lower()} ({a['check']})."
    return out(say, {"links": links[:5], "links_kept": sum(x["check"] == "kept" for x in links), "note": "linked does not prove cause"},
               {"type": "table", "title": "Linked events, each one checked", "columns": ["Event", "When", "Order", "Shared", "By chance", "Check"],
                "rows": [[x["event"], x["time"], x["order"], f"{x['shared_percent']}% ({x['how']})", f"{x['chance_percent']}%", x["check"]] for x in links[:6]]})


def evidence_graph(as_of, incident_id):
    """What led to what, as boxes and lines: earlier events, the main problem, the servers holding it."""
    i = get(incident_id, as_of)
    if not i:
        return None
    sig, main = cases(i, as_of)
    nodes, edges = [], []
    if not main:
        nodes.append({"id": "main", "column": 1, "title": "No problem yet", "sub": "watching after the cleanup"})
        for n, c in enumerate(i["cleanups"]):
            nodes.append({"id": f"e{n}", "column": 0, "title": "Mass cleanup", "sub": f"{c['folder']} at {D.text(c['start'])[11:]}"})
            edges.append({"from": f"e{n}", "to": "main", "label": "trigger seen", "kind": "watch"})
        return {"incident": i["id"], "nodes": nodes, "edges": edges}
    mine = list({x["block"] for x in sig[main]})
    nodes.append({"id": "main", "column": 1, "title": T[main], "sub": f"{len(mine):,} pieces, from {D.text(sig[main][0]['t'])[11:]}"})
    for n, x in enumerate(link_events(as_of, i["id"])["data"].get("links", [])):
        folder = x["event"].startswith("Mass cleanup of ")
        nodes.append({"id": f"e{n}", "column": 0, "title": "Mass cleanup" if folder else x["event"],
                      "sub": f"{x['event'][16:]} at {x['time']}" if folder else f"from {x['time']}"})
        when = "same time" if x["order"] == "same time" else f"{x['gap_seconds']}s {x['order']}"
        edges.append({"from": f"e{n}", "to": "main", "kind": "kept" if x["check"] == "kept" else "rejected",
                      "label": f"{x['shared_percent']}% shared, {when}", "check": x["check"]})
    db = ro()
    use_ids(db, mine)
    held = db.execute("select server,count(distinct block_id) from copies where block_id in c and t<=? group by 1 order by 2 desc limit 5", (D.text(as_of),)).fetchall()
    for n, (server, count) in enumerate(held):
        nodes.append({"id": f"s{n}", "column": 2, "title": server, "sub": f"{count:,} of these pieces"})
        edges.append({"from": "main", "to": f"s{n}", "label": f"{100 * count / len(mine):.1f}%", "kind": "holds"})
    return {"incident": i["id"], "nodes": nodes, "edges": edges}


def build_timeline(as_of, incident_id=None):
    i = get(incident_id, as_of)
    if not i:
        return nothing("No such incident is known at this time.")
    sig, main = cases(i, as_of)
    items = {(c["start"], f"Mass cleanup of {c['folder']} starts", False) for c in i["cleanups"]}
    for k, v in sig.items():
        items.add((v[0]["t"], f"First: {T[k].lower()}", True))
        items.add((i["kinds"][k]["first"], f"{T[k]}: now unusual", True))
        m, c = Counter(x["t"] // 60 for x in v).most_common(1)[0]
        items.add((m * 60, f"Peak: {c} pieces in one minute", True))
    if main:
        items.add((sig[main][-1]["t"], "Latest problem so far", True))
    items = sorted(x for x in items if x[0] <= as_of)
    say = ", then ".join(f"{x.lower() if n else x} at {D.text(t)[11:]}" for n, (t, x, _) in enumerate(items[:2])) + "."
    return out(say, {"timeline": [f"{D.text(t)[11:]} {x}" for t, x, _ in items]},
               {"type": "timeline", "title": "Order of events", "items": [{"time": D.text(t)[11:], "text": x, "bad": b} for t, x, b in items]})


def cleanup_waves(as_of):
    """Earlier mass cleanups as separate waves (within 15 minutes = one), with the delete errors that followed."""
    waves = []
    for c in history()["cleanups"]:
        t = calendar.timegm(time.strptime(c["time"], "%Y-%m-%d %H:%M:%S"))
        if not waves or t - waves[-1]["t"] > 900:
            waves.append({"t": t, "errors": c["delete_errors_next_15_min"]})
    last = None
    for c in ENGINE.cleanups:
        if last is None or c["t"] - last > 900:
            last = c["t"]
            if c["t"] + 900 <= as_of:
                waves.append({"t": c["t"], "errors": len([x for x in seen(as_of, "delete_error") if c["t"] - 60 <= x["t"] <= c["t"] + 900])})
    return waves


def find_similar_past(as_of, incident_id=None):
    """Has this happened before? How long did it last?"""
    i = get(incident_id, as_of)
    if not i:
        return nothing("No such incident is known at this time.")
    sig, main = cases(i, as_of)
    if not main:
        w = cleanup_waves(as_of)
        hit = [x for x in w if x["errors"] >= D.MIN_COUNT]
        return out(f"{len(hit)} of {len(w)} earlier mass cleanups were followed by a burst of delete errors.", {"cleanups": len(w), "followed_by_delete_errors": len(hit)},
                   {"type": "table", "title": "Earlier mass cleanups", "columns": ["When", "Delete errors in 15 min"], "rows": [[D.text(x["t"]), x["errors"]] for x in w[-8:]]})
    rows = [(e["start"], e["minutes"], e["blocks"]) for e in history()["episodes"] if e["kind"] == main]
    for p in ENGINE.incidents:
        if p is not i and main in p["kinds"] and p["last"] <= as_of and p["opened"] < i["opened"]:
            rows.append((D.text(p["opened"]), max(1, round((p["last"] - p["kinds"][main]["first"]) / 60)), len(ENGINE.incident_signals(p, as_of).get(main, []))))
    if not rows:
        return nothing(f"'{T[main]}' has not been unusual before, so there is no past case to compare.")
    mins, size = int(np.median([r[1] for r in rows])), int(np.median([r[2] for r in rows]))
    decided = [{"incident": r["incident"], "action": r["action"], "decision": r["decision"]} for r in memory.rows() if r["problem"] == main][-3:]
    say = f"This has happened {len(rows)} times before, typically lasting {mins} minutes and affecting {size} pieces."
    if decided:
        say += f" Last time, a person {decided[-1]['decision']}: {decided[-1]['action']}."
    return out(say, {"times_before": len(rows), "typical_minutes": mins, "typical_pieces": size, "largest_pieces": max(r[2] for r in rows), "what_people_decided": decided},
               {"type": "table", "title": f"Earlier cases of: {T[main].lower()}", "columns": ["When", "Lasted", "Pieces"], "rows": [[r[0], f"{r[1]} min", r[2]] for r in rows[-8:]]})


# ==================================================================== PREDICTION
def predict_new_pieces(as_of, minutes=10):
    """Early CatBoost model: which new pieces will probably fail?"""
    minutes = max(1, min(int(minutes), 60))
    hits = seen(as_of, "predicted_failure", as_of - minutes * 60)
    new = ro().execute("select count(*) from blocks where created>? and created<=?", (D.text(as_of - minutes * 60 - 60), D.text(as_of - 60))).fetchone()[0]
    if not hits:
        return nothing(f"The early model sees no risky pieces among {new:,} new ones in the last {minutes} minutes.")
    other = {x["block"] for x in ENGINE.signals if x["t"] <= as_of and x["kind"] != "predicted_failure"}
    already = sum(x["block"] in other for x in hits)
    hits = sorted(hits, key=lambda x: -x["score"])
    usual = ENGINE.det.baseline.get("predicted_failure", {}).get("median_per_1000", 0) * new / 1000
    say = f"Of {new:,} pieces already created in the last {minutes} minutes, {len(hits)} look likely to fail (usual is about {round(usual)}); {already} of those already show a problem."
    return out(say, {"looked_back_minutes": minutes, "pieces_created_in_that_time": new, "likely_to_fail": len(hits), "usual": round(usual), "expected_real_failures": round(len(hits) * early_precision()), "already_showing_a_problem": already},
               {"type": "table", "title": "Pieces most likely to fail", "columns": ["Piece", "Chance", "Created", "Problem already?"],
                "rows": [[x["block"], f"{100 * x['score']:.1f}%", D.text(x["t"] - 60)[11:], "yes" if x["block"] in other else "not yet"] for x in hits[:8]],
                "stats": [["Likely to fail", len(hits)], ["Usual", round(usual)], ["New pieces", f"{new:,}"]]})


def next_five(as_of, kind):
    """(expected, low, high) problems in the next 5 minutes from the forecast model, or None."""
    ser = {int(k): v for k, v in history()["series_5min"].get(kind, {}).items()}

    def count(end):          # the 5 minutes up to `end`; anything before the replay comes from the history
        return len(seen(end, kind, end - 299)) + (ser.get((end - 1) // 300, 0) if end - 300 < ENGINE.start_time else 0)
    traffic = ro().execute("select count(*) from blocks where created>? and created<=?", (D.text(as_of - 300), D.text(as_of))).fetchone()[0]
    return forecaster.predict([count(as_of - 300 * j) for j in range(forecaster.LAGS)], traffic, kind)


def forecast(as_of, incident_id=None):
    """What happens next? A forecast model for the common problems, past similar moments for the rest."""
    i = get(incident_id, as_of)
    sig, main = cases(i, as_of) if i else ({}, None)
    if i and not main:
        w = cleanup_waves(as_of)
        hit = [x["errors"] for x in w if x["errors"] >= D.MIN_COUNT]
        pct = round(100 * len(hit) / len(w))
        lo, hi = min(hit), max(hit)
        risk = level(pct).title()
        return out(f"{risk} risk of delete errors next: {len(hit)} of {len(w)} earlier cleanups had them. Their size cannot be predicted; it has ranged from {lo:,} to {hi:,} pieces.",
                   {"risk": risk, "expects": "delete errors", "cleanups_followed": len(hit), "based_on_cleanups": len(w), "chance_percent": pct, "size": f"cannot be predicted, past range {lo} to {hi}"},
                   {"type": "stats", "title": "What is likely next", "items": [["Risk", risk], ["Delete errors", f"{pct}% chance"], ["Size", "hard to predict"], ["Past sizes", f"{lo:,} to {hi:,} pieces"], ["Based on", f"{len(w)} earlier cleanups"]]})
    kind = main or "predicted_failure"
    now5 = len(seen(as_of, kind, as_of - 300))
    prev5 = len(seen(as_of - 300, kind, as_of - 600))
    ser = {int(k): v for k, v in history()["series_5min"].get(kind, {}).items()}
    ratios = [ser.get(x + 1, 0) / v for x, v in ser.items() if v >= max(D.MIN_COUNT, 0.4 * now5)]
    trend = "rising" if now5 > 1.3 * prev5 + 3 else "falling" if prev5 > 1.3 * now5 + 3 else "steady"
    limit = next((r["alert_above"] for r in detect_anomalies(as_of)["data"]["problems"] if r["problem"] == T[kind]), D.MIN_COUNT)
    # High: above its alert level and not falling.  Medium: above it but falling, or half way there and rising.
    risk = ("High" if trend != "falling" else "Medium") if now5 >= limit else "Medium" if trend == "rising" and now5 >= 0.5 * limit else "Low"
    data = {"risk": risk, "problem": T[kind], "trend": trend, "previous_5_min": prev5, "last_5_min": now5, "alert_above": limit}
    items = [["Risk", risk], ["Trend", trend], ["Previous 5 min", prev5], ["Last 5 min", now5]]
    head = f"{risk} risk: {T[kind].lower()} is {trend} ({prev5}, then {now5} in 5 minutes)."
    ahead = next_five(as_of, kind) if now5 >= D.MIN_COUNT else None
    if ahead:
        expected, lo, hi = ahead
        return out(f"{head} Expect about {expected} in the next 5 minutes; 9 times in 10 it should be {lo} to {hi}.",
                   {**data, "next_5_min_expected": expected, "next_5_min_range": [lo, hi], "range_holds": "about 9 times in 10"},
                   {"type": "stats", "title": "Next 5 minutes", "items": items + [["Next 5 min", f"about {expected}"], ["9 in 10 range", f"{lo} to {hi}"]]})
    if now5 < D.MIN_COUNT or len(ratios) < 5:
        why = "It is too small to forecast." if now5 < D.MIN_COUNT else "There are too few similar past cases to forecast a number."
        return out(f"{head} {why}", {**data, "forecast": why}, {"type": "stats", "title": "Trend", "items": items + [["Next 5 min", "not enough history" if now5 >= D.MIN_COUNT else "low"]]})
    lo, hi = (round(now5 * float(np.quantile(ratios, q))) for q in (.2, .8))
    if hi == 0:        # in the past, bursts like this were usually over 5 minutes later: say that, not "0 to 0"
        why = "Most similar past bursts had stopped 5 minutes later."
        risk = "Medium" if risk == "High" else risk
        return out(f"{risk} risk: {T[kind].lower()} is {trend} ({prev5}, then {now5} in 5 minutes). {why}", {**data, "risk": risk, "forecast": why, "based_on_similar_moments": len(ratios)},
                   {"type": "stats", "title": "Next 5 minutes", "items": [["Risk", risk]] + items[1:] + [["Next 5 min", "usually stops"], ["Based on", f"{len(ratios)} similar moments"]]})
    return out(f"{head} Expect {lo} to {hi} in the next 5 minutes.", {**data, "next_5_min_range": [lo, hi], "based_on_similar_moments": len(ratios)},
               {"type": "stats", "title": "Next 5 minutes", "items": items + [["Next 5 min", f"{lo} to {hi}"], ["Based on", f"{len(ratios)} similar moments"]]})


def rank_server_risk(as_of, minutes=30):
    """Beta-binomial risk per server, so a server with few pieces is not judged on luck."""
    minutes = max(10, min(int(minutes), 120))
    bad = {x["block"] for x in ENGINE.signals if as_of - minutes * 60 <= x["t"] <= as_of and x["kind"] != "delete_error"}
    if not bad:
        return nothing(f"No problems with new data in the last {minutes} minutes, so no server is at risk.")
    db = ro()
    use_ids(db, list(bad))
    lo, hi = D.text(as_of - minutes * 60), D.text(as_of)
    n = dict(db.execute("select server,count(distinct block_id) from copies where t>? and t<=? group by 1", (lo, hi)))
    k = dict(db.execute("select server,count(distinct block_id) from copies where t>? and t<=? and block_id in c group by 1", (lo, hi)))
    avg = sum(k.values()) / max(sum(n.values()), 1)
    a, b = max(50 * avg, 0.1), 50 * (1 - avg)
    rows = [{"server": s, "problem_percent": round(100 * k.get(s, 0) / n[s], 1), "pieces": n[s], "sure_percent": round(100 * float(stats.beta.sf(min(2 * avg, 1), a + k.get(s, 0), b + n[s] - k.get(s, 0))), 1)} for s in n]
    rows.sort(key=lambda r: (-r["sure_percent"], -r["problem_percent"]))
    hot = [r for r in rows if r["sure_percent"] >= 99]
    say = (f"{len(hot)} of {len(rows)} servers are clearly riskier than average; the worst is {hot[0]['server']} ({hot[0]['problem_percent']}% of its pieces, average {100 * avg:.1f}%)."
           if hot else f"No server is clearly riskier than the others (average {100 * avg:.1f}%).")
    return out(say, {"average_percent": round(100 * avg, 1), "risky_servers": hot[:4]},
               {"type": "table", "title": f"Riskiest servers, last {minutes} minutes", "columns": ["Server", "Pieces with problems", "Pieces", "Sure it is 2x average"],
                "rows": [[r["server"], f"{r['problem_percent']}%", r["pieces"], f"{r['sure_percent']}%"] for r in rows[:6]]})


# ==================================================================== RECOMMENDATION
def estimate_impact(as_of, incident_id=None):
    """Is any data actually in danger?"""
    i = get(incident_id, as_of)
    if not i:
        return nothing("No such incident is known at this time.")
    sig, main = cases(i, as_of)
    if not main:
        return out("No file pieces are affected yet.", {"affected": 0}, {"type": "stats", "title": "Impact", "items": [["Affected pieces", 0]]})
    blocks = list({x["block"] for v in sig.values() for x in v})
    n, dele, short = len(blocks), 0, 0
    db = ro()
    use_ids(db, blocks)
    if main == "delete_error":
        gone = [c["folder"] for c in ENGINE.cleanups if c["t"] <= as_of]
        dele = db.execute(f"select count(*) from blocks where id in c and folder in ({','.join('?' * len(gone))})", gone).fetchone()[0] if gone else 0
    else:
        short = db.execute("select count(*) from blocks where id in c and (third_copy is null or third_copy>?)", (D.text(as_of),)).fetchone()[0]
    past = [e["minutes"] for e in history()["episodes"] if e["kind"] == main]
    lasted = f"about {int(np.median(past))} minutes" if past else "unknown"
    risk = "low" if dele >= 0.8 * n else "high" if short >= 10 else "medium"
    say = {"low": f"Low risk to data: {dele:,} of {n:,} affected pieces were being deleted anyway.",
           "high": f"{short:,} of {n:,} affected pieces do not have 3 copies yet, so that data is at risk.",
           "medium": f"{n:,} pieces are affected and {short} of them lack 3 copies."}[risk]
    return out(say, {"affected": n, "being_deleted_anyway": dele, "without_3_copies": short, "data_risk": risk, "similar_cases_lasted": lasted},
               {"type": "stats", "title": "Impact", "items": [["Affected pieces", f"{n:,}"], ["Being deleted anyway", f"{dele:,}"], ["Without 3 copies", f"{short:,}"], ["Data risk", risk], ["Usually lasts", lasted]]})


def rank_actions(as_of, incident_id=None):
    """Match the runbook's conditions to the evidence, then rank: how much it helps x how sure we are / effort."""
    i = get(incident_id, as_of)
    unusual = [r for r in detect_anomalies(as_of)["data"]["problems"] if r["label"] == "anomaly"]
    if not i or (not incident_id and as_of - min(i["last"], as_of) > D.CLOSE_AFTER):
        if unusual:
            return nothing("Something is above its usual level but no incident is open yet. Keep watching.")
        return out("No action needed: every problem is at its usual level.", {"actions": [], "reason": "all problems at usual level"}, {"type": "actions", "title": "Recommended actions", "incident": None, "actions": []})
    sig, main = cases(i, as_of)
    f = find_common_factors(as_of, i["id"])["data"] if main else {}
    imp = estimate_impact(as_of, i["id"])["data"]
    risky = rank_server_risk(as_of)["data"].get("risky_servers", [])
    ev = {"kind": main, "kinds": set(sig), "n": imp.get("affected", 0), "cleanup": bool(i["cleanups"]) or f.get("folder_being_deleted", False),
          "folder": f.get("main_folder") or (i["cleanups"][-1]["folder"] if i["cleanups"] else None), "servers": f.get("servers_standing_out", []),
          "factors": f.get("factors", []), "deleted": imp.get("being_deleted_anyway", 0), "short": imp.get("without_3_copies", 0), "risky": [r["server"] for r in risky]}
    problem = main or "mass_cleanup"
    acts = []
    for r in runbook.match(ev):
        score = round({"all": 3, "many": 2, "some": 1}[r["helps"]] * {"high": 3, "medium": 2, "low": 1}[r["sure"]] / {"low": 1, "medium": 1.5, "high": 2.5}[r["effort"]], 1)
        before = memory.past(problem, r["id"])
        acts.append({"id": r["id"], "action": r["do"], "why": r["why"], "impact": r["impact"], "risk": r["risk"], "source": f"{r['runbook']} {r['title']}", "helps": r["helps"], "sure": r["sure"],
                     "effort": r["effort"], "score": score, "before": before, "held_back": bool(before and before["last"] == "rejected")})
    acts = sorted(acts, key=lambda a: (a["held_back"], -a["score"]))
    acts = [a for a in acts if not a["held_back"]][:4] + [a for a in acts if a["held_back"]]
    offered = [a for a in acts if not a["held_back"]]
    held = len(acts) - len(offered)
    if offered:
        say = f"First: {offered[0]['action'][0].lower()}{offered[0]['action'][1:]}."
    elif held:
        say = "Every matching action was rejected before; investigate by hand."
    else:
        say = "No runbook fits this problem; investigate by hand."
    if offered and held:
        say += f" {held} action{'s were' if held > 1 else ' was'} rejected before and {'are' if held > 1 else 'is'} held back."
    facts = [{"action": a["action"], "rejected_before": True} if a["held_back"] else {"action": a["action"], "why": a["why"], "sure": a["sure"], "effort": a["effort"], "risk": a["risk"], "runbook": a["id"]} for a in acts]
    return out(say, {"actions": facts}, {"type": "actions", "title": "Recommended actions", "incident": i["id"], "problem": problem, "actions": acts, "empty": say, "lasts": imp.get("similar_cases_lasted")})
