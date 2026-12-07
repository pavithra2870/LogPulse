"""HDFS agent graph:

    load -> live_rules  \
         -> early_model  -> decide -> explain -> verify -> END

Signals are grouped into bursts, so one alert covers many blocks. An alert is raised when a burst
reaches MIN_BLOCKS blocks, using only what had been logged by then. The full CatBoost model and the
labels are looked at only afterwards (confirmation and scoring).
"""
import json
from functools import lru_cache
from typing import Any, TypedDict

import pandas as pd
from langgraph.graph import END, START, StateGraph

from . import explain
from .hdfs_prepare import OUT

GAP = pd.Timedelta(minutes=20)      # a quiet gap this long ends a burst
MAX_LEN = pd.Timedelta(minutes=70)  # and a burst is at most this long
MIN_BLOCKS = 10                     # smaller bursts are set aside

# signal type -> (title, severity, events that raise it, what happened to the file pieces)
# A "block" is shown to people as a "file piece".
TYPES = {
    "predicted_failure": ("New data likely to fail", "high", None, "already looked unhealthy within {early}s of being created"),
    "write_error": ("Errors while saving data", "high", {"E7", "E8", "E10", "E12", "E14"}, "hit an error while being saved"),
    "stalled_write": ("Backup copies missing", "high", None, "still did not have all 3 copies after {stall} seconds"),
    "delete_error": ("Delete failed, data not found", "medium", {"E20"}, "could not be deleted because the server did not have them"),
    "unexpected_copy": ("Extra copies nobody expected", "medium", {"E27", "E28"}, "showed up as a duplicate or leftover copy"),
    "empty_packet": ("Empty data received", "medium", {"E13"}, "received empty data while being saved"),
    "copy_failed": ("Copying to another server failed", "medium", {"E17", "E29"}, "could not be copied to another server"),
}


class State(TypedDict, total=False):
    run: str
    use_ai: bool
    lines: Any
    blocks: Any
    models: dict
    volume: list
    rule_signals: Any
    early_signals: Any
    findings: list
    cleared: list
    ai: dict
    stats: dict
    kpis: list


@lru_cache(maxsize=1)
def data():
    if not (OUT / "lines.parquet").exists():
        raise FileNotFoundError("Prepare HDFS first: python -m backend.agents.log_analysis.hdfs_prepare")
    return (pd.read_parquet(OUT / "lines.parquet"), pd.read_parquet(OUT / "test_blocks.parquet"),
            json.loads((OUT / "models.json").read_text()), json.loads((OUT / "volume.json").read_text()))


def load(state):
    lines, blocks, models, volume = data()
    return {"lines": lines, "blocks": blocks, "models": models, "volume": volume,
            "stats": {"lines": models["log_lines"], "start": models["start"][:19], "end": models["end"][:19], "blocks": int(len(blocks))}}


def live_rules(state):
    lines, blocks, models = state["lines"], state["blocks"], state["models"]
    frames = []
    for kind, (_, _, events, _) in TYPES.items():
        if events:
            hit = lines[lines["event"].isin(events)].sort_values("time").drop_duplicates("block")
            frames.append(hit[["block", "time"]].assign(kind=kind))
    # stalled: no third copy within the limit, noticed the moment the limit passes
    due = blocks["alloc"] + pd.Timedelta(seconds=models["stall_after_s"])
    stalled = (due <= pd.Timestamp(models["end"])) & (blocks["third_copy"].isna() | (blocks["third_copy"] > due))
    frames.append(pd.DataFrame({"block": blocks.loc[stalled, "BlockId"], "time": due[stalled], "kind": "stalled_write"}))
    return {"rule_signals": pd.concat(frames, ignore_index=True)}


def early_model(state):
    blocks, wait = state["blocks"], state["models"]["early_seconds"]
    hit = blocks[blocks["early_flag"] & blocks["alloc"].notna()]
    return {"early_signals": pd.DataFrame({"block": hit["BlockId"], "time": hit["alloc"] + pd.Timedelta(seconds=wait), "kind": "predicted_failure"})}


def bursts(signals):
    for kind, g in signals.sort_values("time").groupby("kind", sort=False):
        start, last, rows = None, None, []
        for r in g.itertuples():
            if rows and (r.time - last > GAP or r.time - start > MAX_LEN):
                yield kind, pd.DataFrame(rows)
                rows = []
            if not rows:
                start = r.time
            rows.append({"block": r.block, "time": r.time})
            last = r.time
        if rows:
            yield kind, pd.DataFrame(rows)


def evidence(lines, blocks_in_burst, kind, upto):
    """Log lines of the first few blocks of the burst."""
    sample = blocks_in_burst["block"].head(3).tolist()
    d = lines[lines["block"].isin(sample)]
    events = TYPES[kind][2]
    d = d[d["event"].isin(events | {"E22"})] if events else d
    d = d.sort_values("time").groupby("block").head(4).sort_values("time").head(10)
    return [{"time": str(r.time), "level": r.level, "message": r.message[:220]} for r in d.itertuples()]


def decide(state):
    lines, blocks, models = state["lines"], state["blocks"], state["models"]
    truth = dict(zip(blocks["BlockId"], blocks["Label"].eq("Fail")))
    confirmed = dict(zip(blocks["BlockId"], blocks["model_flag"]))
    writes = lines[lines["event"] == "E5"][["block", "server"]].drop_duplicates()
    average = writes["server"].nunique() and 3 / writes["server"].nunique()
    signals = pd.concat([state["rule_signals"], state["early_signals"]], ignore_index=True)

    findings, small = [], []
    for kind, g in bursts(signals):
        title, severity, _, says = TYPES[kind]
        if len(g) < MIN_BLOCKS:
            small.append({"entity": title, "why": f"only {len(g)} block(s)"})
            continue
        ids = g["block"]
        raised, ended = g["time"].iat[MIN_BLOCKS - 1], g["time"].iat[-1]
        agree = float(ids.map(confirmed).mean())
        top = writes[writes["block"].isin(ids)]["server"].value_counts().head(1)
        server, share = (top.index[0], float(top.iat[0] / len(g))) if len(top) else (None, 0.0)
        hot = bool(server) and share >= max(0.2, 5 * average)
        says_now = says.format(early=models["early_seconds"], stall=f"{models['stall_after_s']:.0f}")
        facts = {"blocks_when_raised": MIN_BLOCKS, "blocks_total": int(len(g)), "from": str(g["time"].iat[0])[11:16], "to": str(ended)[11:16],
                 "full_model_confirms_percent": round(agree * 100)}
        if hot:
            facts.update(busiest_server=server, blocks_on_that_server_percent=round(share * 100))
        findings.append({
            "type": kind, "title": title, "entity": f"Server {server}" if hot else "Many servers", "severity": severity,
            "alert_text": f"{MIN_BLOCKS} file pieces {says_now}.",
            "headline": f"{len(g):,} file pieces {says_now} ({facts['from']} to {facts['to']})."
                        + (f" {facts['blocks_on_that_server_percent']}% of them are on server {server}." if hot else ""),
            "pending_note": f"Still happening. This alert was raised after the first {MIN_BLOCKS}; more may follow.",
            "detected_at": raised, "confirmed_at": ended, "lead_time_s": None,
            "confidence": "high" if agree >= 0.8 else "medium" if agree >= 0.4 else "low",
            "facts": facts, "blocks": ids.tolist(), "evidence": evidence(lines, g, kind, ended),
            "detectors": ["early model (first %ds)" % models["early_seconds"] if kind == "predicted_failure" else "live rule", "full CatBoost model (confirmation)"],
            "truth_note": f"{int(ids.map(truth).sum()):,} of {len(g):,} really failed",
        })
    findings.sort(key=lambda f: f["detected_at"])
    for i, f in enumerate(findings, 1):
        f["id"] = f"H-{i:02d}"
        f["detected_at"], f["confirmed_at"] = str(f["detected_at"]), str(f["confirmed_at"])
    return {"findings": findings, "cleared": small}


def run_explain(state):
    findings = state["findings"]
    for f in findings:
        f["system"] = "HDFS storage cluster (each file block is kept as 3 copies on different servers)"
    slim = [{k: v for k, v in f.items() if k != "blocks"} for f in findings]
    if not state.get("use_ai", True):
        for f in findings:
            f["explanation"] = explain.rules_text(f)
        return {"findings": findings, "ai": {"model": None}}
    done, notes = explain.explain_all(slim)
    for f, e in zip(findings, done):
        f["explanation"] = e["explanation"]
    return {"findings": findings, "ai": notes}


def verify(state):
    lines, blocks, models = state["lines"], state["blocks"], state["models"]
    known = set(lines["message"].str[:220])
    alerted = set()
    for f in state["findings"]:
        f["verified"] = bool(f["evidence"]) and all(e["message"] in known for e in f["evidence"])
        alerted |= set(f.pop("blocks"))
    failed = set(blocks.loc[blocks["Label"] == "Fail", "BlockId"])
    caught = len(alerted & failed)
    kpis = [
        {"label": "Log lines in period", "value": f"{state['stats']['lines']:,}", "sub": f"{len(blocks):,} new blocks"},
        {"label": "Alerts", "value": str(len(state["findings"])), "sub": f"{len(state['cleared'])} tiny bursts set aside"},
        {"label": "Failed blocks in alerts", "value": f"{caught / max(len(failed), 1):.0%}", "sub": f"{caught:,} of {len(failed):,}"},
        {"label": "Alerted blocks that failed", "value": f"{caught / max(len(alerted), 1):.0%}", "sub": f"{caught:,} of {len(alerted):,}"},
    ]
    return {"findings": state["findings"], "kpis": kpis}


@lru_cache(maxsize=1)
def build():
    g = StateGraph(State)
    for name, fn in [("load", load), ("live_rules", live_rules), ("early_model", early_model),
                     ("decide", decide), ("explain", run_explain), ("verify", verify)]:
        g.add_node(name, fn)
    g.add_edge(START, "load")
    g.add_edge("load", "live_rules")
    g.add_edge("load", "early_model")
    g.add_edge(["live_rules", "early_model"], "decide")
    g.add_edge("decide", "explain")
    g.add_edge("explain", "verify")
    g.add_edge("verify", END)
    return g.compile()


STEP_NOTE = {
    "load": lambda s: f"Read {s['stats']['lines']:,} lines, {s['stats']['blocks']:,} blocks",
    "live_rules": lambda s: f"{len(s['rule_signals']):,} problem signals",
    "early_model": lambda s: f"{len(s['early_signals']):,} blocks predicted to fail",
    "decide": lambda s: f"Grouped into {len(s['findings'])} alerts",
    "explain": lambda s: (f"AI wrote {s['ai'].get('from_ai', 0) + s['ai'].get('from_cache', 0)}, rules wrote {s['ai'].get('failed', 0) + s['ai'].get('rejected', 0)}"
                          if s["ai"].get("model") else "Written by rules (AI off)"),
    "verify": lambda s: f"{sum(f['verified'] for f in s['findings'])} of {len(s['findings'])} backed by real log lines",
}


def result(state):
    m = state["models"]
    rows = [(f"Early model: first {m['early_seconds']} seconds", m["early"]), ("Full model: whole history (CatBoost)", m["catboost"]),
            ("No labels: Isolation Forest", m["isolation_forest"])]
    return {"findings": state["findings"], "cleared": state["cleared"], "volume": state["volume"], "ai": state["ai"], "stats": state["stats"],
            "kpis": state["kpis"], "run_name": "Last 20% of the log (unseen by the models)",
            "models": {"test_blocks": m["test_blocks"], "test_failed": m["test_failed"],
                       "rows": [{"name": n, **s} for n, s in rows]}}
