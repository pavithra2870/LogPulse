"""The LangGraph for Agent 1:

    load -> vm_checks  \
         -> system_checks -> decide -> explain -> verify -> END
"""
import time
from functools import lru_cache
from typing import Any, TypedDict

import pandas as pd
from langgraph.graph import END, START, StateGraph

from backend.data import parse

from . import config, explain, hdfs_graph, system_checks, vm_checks


class State(TypedDict, total=False):
    run: str
    use_ai: bool
    df: Any
    vm_candidates: list
    baseline: dict
    n_vms: int
    system_findings: list
    volume: list
    findings: list
    cleared: list
    ai: dict
    stats: dict
    kpis: list


@lru_cache(maxsize=1)
def logs():
    if not config.LOGS.exists():
        raise FileNotFoundError("Run the data pipeline first: python -m backend.data.run_pipeline")
    return pd.read_parquet(config.LOGS)


def load(state):
    df = logs()
    d = df[df["source"] == state["run"]]
    return {"df": df, "stats": {"lines": int(len(d)), "start": str(d["timestamp"].min())[:19], "end": str(d["timestamp"].max())[:19]}}


def run_vm_checks(state):
    candidates, base, n = vm_checks.check(state["df"], state["run"])
    return {"vm_candidates": candidates, "baseline": base, "n_vms": n}


def run_system_checks(state):
    findings, minutes = system_checks.check(state["df"], state["run"])
    m = minutes[minutes["source"] == state["run"]].sort_values("minute")
    return {"system_findings": findings, "volume": [{"t": str(r.minute)[:19], "lines": int(r.lines)} for r in m.itertuples()]}


def _vm_finding(c, df, base):
    """Turn a VM candidate into a finding, or None if the decision step calls it a spike."""
    extreme = c["z"] is not None and c["z"] >= config.Z_EXTREME
    agree = c["slow_rule"] and c["forest_flag"]
    stuck = c["alarm"] is not None and not c["finished"]
    if not (stuck or agree or extreme):
        return None
    detectors = (["live start-time alarm"] if c["alarm"] else []) + (["slow-start rule"] if c["slow_rule"] else []) + (["Isolation Forest"] if c["forest_flag"] else [])
    d = df[df["instance_id"] == c["instance_id"]].sort_values("timestamp")
    key = d[d["message"].str.contains("Creating image|VM Started|spawned|seconds to build|seconds to spawn|Terminating", regex=True, na=False)]
    detected = c["alarm"]["detected_at"] if c["alarm"] else c["t_ready"]
    short = c["instance_id"][:8]
    facts = {"normal_start_seconds": round(base["boot_median"], 1), "slowest_normal_start_seconds": round(base["boot_max"], 1)}
    if pd.notna(c["boot_s"]):
        facts["image_to_vm_start_seconds"] = round(float(c["boot_s"]), 1)
    if pd.notna(c["spawn_s"]):
        facts.update(reported_spawn_seconds=round(float(c["spawn_s"]), 1), normal_spawn_seconds=round(base["spawn_median"], 1))
    if stuck:
        kind, title, severity = "stuck_vm_start", "VM stuck while starting", "high"
        headline = f"VM {short} {c['alarm']['what']} after {c['alarm']['waited_s']:.1f}s and never became ready."
    else:
        kind, title, severity = "slow_vm_start", "VM took too long to start", "high" if extreme else "medium"
        headline = f"VM {short} took {c['boot_s']:.1f}s to start; normal is {base['boot_median']:.1f}s."
    alert = f"VM {short} {c['alarm']['what']} {c['alarm']['waited_s']:.1f}s after creating its disk image." if c["alarm"] else headline
    lead = None
    if c["alarm"] and c["finished"]:
        lead = round((c["t_ready"] - c["alarm"]["detected_at"]).total_seconds(), 1)
        facts["warned_seconds_before_ready"] = lead
    return {"type": kind, "title": title, "entity": f"VM {short}", "instance_id": c["instance_id"], "severity": severity,
            "headline": headline, "alert_text": alert, "detected_at": detected, "confirmed_at": c["t_ready"] if c["finished"] else None, "lead_time_s": lead,
            "confidence": "high" if (agree and extreme) or stuck else "medium", "facts": facts,
            "evidence": system_checks.lines(key, 6), "detectors": detectors}


def _headline(f):
    x = f["facts"]
    return {
        "login_failure": "The API could not verify logins.",
        "traffic_stopped": f"API requests fell from {x.get('requests_per_min_before')} to {x.get('requests_per_min_now')} a minute.",
        "slow_requests": f"95% of requests took up to {x.get('p95_seconds')}s; normal is {x.get('normal_p95_seconds')}s.",
        "recurring_error": "The image cache cleanup has now failed a second time with the same error.",
    }[f["type"]]


def _group_slow(items, base):
    """Several VMs slow at the same step = one incident, with each VM listed inside it."""
    if len(items) < 2:
        return items
    items.sort(key=lambda f: f["detected_at"])
    times = [f["facts"]["image_to_vm_start_seconds"] for f in items]
    members = [{"vm": f["instance_id"][:8], "instance_id": f["instance_id"], "detected_at": str(f["detected_at"])[:23],
                "confirmed_at": str(f["confirmed_at"])[:23], "start_seconds": f["facts"]["image_to_vm_start_seconds"],
                "lead_time_s": f["lead_time_s"]} for f in items]
    evidence = []
    for f in items:
        evidence += [{**e, "who": f["instance_id"][:8]} for e in f["evidence"] if any(k in e["message"] for k in ("Creating image", "VM Started", "spawned"))]
    leads = [f["lead_time_s"] for f in items if f["lead_time_s"] is not None]
    return [{"type": "vms_slow", "title": "VMs slow to start", "entity": "Compute server",
             "severity": "high", "confidence": "high", "detected_at": items[0]["detected_at"],
             "confirmed_at": max(f["confirmed_at"] for f in items), "lead_time_s": None,
             "alert_text": items[0]["alert_text"],
             "headline": f"{len(items)} VMs took {min(times)} to {max(times)}s to start; normal is {base['boot_median']:.1f}s.",
             "pending_note": "Still developing. More VMs may join this incident.",
             "facts": {"vms": len(items), "fastest_seconds": min(times), "slowest_seconds": max(times),
                       "normal_start_seconds": round(base["boot_median"], 1), "slowest_normal_start_seconds": round(base["boot_max"], 1),
                       "earliest_warning_lead_seconds": max(leads) if leads else None},
             "members": members, "evidence": evidence, "detectors": sorted({d for f in items for d in f["detectors"]})}]


def decide(state):
    """Keep real incidents, set aside one-off spikes, order by the time they were detected."""
    findings, cleared = [], []
    for c in state["vm_candidates"]:
        f = _vm_finding(c, state["df"], state["baseline"])
        if f:
            findings.append(f)
        else:
            cleared.append({"entity": f"VM {c['instance_id'][:8]}", "why": "slow only" if c["slow_rule"] else "unusual profile only, start time normal"
                            if c["forest_flag"] else "short delay, within limits once finished"})
    slow = [f for f in findings if f["type"] == "slow_vm_start"]
    findings = [f for f in findings if f["type"] != "slow_vm_start"] + _group_slow(slow, state["baseline"])
    for f in state["system_findings"]:
        f.update(headline=_headline(f), alert_text=_headline(f), confirmed_at=None, lead_time_s=None, confidence="high" if f["severity"] == "high" else "medium")
        findings.append(f)
    findings.sort(key=lambda f: f["detected_at"])
    for i, f in enumerate(findings, 1):
        f.pop("kind", None)
        f["id"] = f"F-{i:02d}"
        f["detected_at"] = str(f["detected_at"])[:23]
        f["confirmed_at"] = str(f["confirmed_at"])[:23] if f.get("confirmed_at") is not None else None
    return {"findings": findings, "cleared": cleared}


def run_explain(state):
    findings = state["findings"]
    if not state.get("use_ai", True):
        for f in findings:
            f["explanation"] = explain.rules_text(f)
        return {"findings": findings, "ai": {"model": None}}
    findings, notes = explain.explain_all(findings)
    return {"findings": findings, "ai": notes}


def verify(state):
    """Every finding must have proof, and its log lines must exist in the data."""
    messages = set(state["df"].loc[state["df"]["source"] == state["run"], "message"].str[:220])
    for f in state["findings"]:
        f["verified"] = all(e["message"] in messages for e in f["evidence"]) and bool(f["evidence"] or f["facts"])
    labels = parse.load_labels()
    flagged = set()
    for f in state["findings"]:
        ids = [m["instance_id"] for m in f.get("members", [])] or ([f["instance_id"]] if f.get("instance_id") else [])
        flagged |= set(ids)
        f["labelled"] = None
        if f.get("members"):
            for m in f["members"]:
                m["labelled"] = m["instance_id"] in labels
            f["truth_note"] = f"{len(set(ids) & labels)} of {len(ids)} are failures in the labels"
        elif ids:
            f["labelled"] = ids[0] in labels
    score = None
    if state["run"] == "abnormal":      # labels are only used here, to score the result
        score = {"labelled_failures": len(labels), "caught": len(flagged & labels), "other_vm_alerts": len(flagged - labels)}
    kpis = [{"label": "Log lines read", "value": f"{state['stats']['lines']:,}", "sub": f"{state['n_vms']:,} VMs checked"},
            {"label": "Alerts", "value": str(len(state["findings"])), "sub": f"{len(state['cleared'])} one-off spikes set aside"},
            {"label": "Failures caught", "value": f"{score['caught']} of {score['labelled_failures']}", "sub": f"{score['other_vm_alerts']} other VM flagged"}
            if score else {"label": "VMs flagged", "value": str(len(flagged)), "sub": "this run has no injected failures"}]
    return {"findings": state["findings"], "kpis": kpis, "stats": {**state["stats"], "vms": state["n_vms"], "score": score}}


@lru_cache(maxsize=1)
def build():
    g = StateGraph(State)
    for name, fn in [("load", load), ("vm_checks", run_vm_checks), ("system_checks", run_system_checks),
                     ("decide", decide), ("explain", run_explain), ("verify", verify)]:
        g.add_node(name, fn)
    g.add_edge(START, "load")
    g.add_edge("load", "vm_checks")
    g.add_edge("load", "system_checks")
    g.add_edge(["vm_checks", "system_checks"], "decide")
    g.add_edge("decide", "explain")
    g.add_edge("explain", "verify")
    g.add_edge("verify", END)
    return g.compile()


STEP_NOTE = {
    "load": lambda s: f"Read {s['stats']['lines']:,} log lines",
    "vm_checks": lambda s: f"Checked {s['n_vms']:,} VMs, {len(s['vm_candidates'])} looked odd",
    "system_checks": lambda s: f"{len(s['system_findings'])} system problems",
    "decide": lambda s: f"{len(s['findings'])} findings, {len(s['cleared'])} set aside as spikes",
    "explain": lambda s: (f"AI wrote {s['ai'].get('from_ai', 0) + s['ai'].get('from_cache', 0)}, rules wrote {s['ai'].get('failed', 0) + s['ai'].get('rejected', 0)}"
                          if s["ai"].get("model") else "Written by rules (AI off)"),
    "verify": lambda s: f"{sum(f['verified'] for f in s['findings'])} of {len(s['findings'])} backed by real log lines",
}


def stream(run="abnormal", use_ai=True, dataset="openstack"):
    """Yield ('step', {...}) after each graph node and finally ('result', {...})."""
    hdfs = dataset == "hdfs"
    run = "test" if hdfs else run
    app, notes = (hdfs_graph.build(), hdfs_graph.STEP_NOTE) if hdfs else (build(), STEP_NOTE)
    state, t0 = {}, time.time()
    for update in app.stream({"run": run, "use_ai": use_ai}, stream_mode="updates"):
        for node, change in update.items():
            state.update(change or {})
            yield "step", {"node": node, "note": notes[node](state), "seconds": round(time.time() - t0, 1)}
    body = hdfs_graph.result(state) if hdfs else {
        "run_name": config.RUNS[run], "findings": state["findings"], "cleared": state["cleared"], "volume": state["volume"],
        "baseline": state["baseline"], "ai": state["ai"], "stats": state["stats"], "kpis": state["kpis"]}
    yield "result", {"dataset": dataset, "run": run, **body, "seconds": round(time.time() - t0, 1)}


def analyse(run="abnormal", use_ai=True, dataset="openstack"):
    """Run the agent and return the result (what the next agents will consume)."""
    for kind, data in stream(run, use_ai, dataset):
        if kind == "result":
            return data
