"""Evaluation framework for Agent 1:   python -m backend.agents.log_analysis.eval_agent

Four questions, for both datasets:
  1 Detection    does it find the failures?            (precision / recall / F1 against labels)
  2 Earliness    does it warn before the end?          (seconds of warning)
  3 Trust        is each explanation grounded?         (number check, real evidence, AI judge)
  4 Reliability  is it repeatable and fast?            (same answer twice, run time, fallbacks)
Labels are used only here, to score. Writes data/processed/agent_eval.json (shown on the dashboard).
"""
import json
import re
import statistics as st
import tempfile
import time
from pathlib import Path

import pandas as pd

from backend.data import parse
from backend.data.analysis import scores

from . import config, explain, graph, hdfs_graph, vm_checks

OUT = config.ROOT / "data" / "processed" / "agent_eval.json"
JUDGES = ["qwen/qwen3.8-27b", "openai/gpt-oss-20b"]     # first that answers; different from the writer model


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return {"tp": int(tp), "fp": int(fp), "fn": int(fn), "precision": p, "recall": r, "f1": 2 * p * r / (p + r) if p + r else 0.0}


def spread(values):
    return {"n": len(values), "min": float(min(values)), "median": float(st.median(values)), "max": float(max(values))} if values else {"n": 0}


# ------------------------------------------------------------------ OpenStack
def openstack():
    labels = parse.load_labels()
    runs, findings = {}, []
    for run in config.RUNS:
        t = time.time()
        a = graph.analyse(run, use_ai=False)
        seconds = time.time() - t
        b = graph.analyse(run, use_ai=False)
        key = lambda r: [(f["detected_at"], f["headline"]) for f in r["findings"]]
        members = [m for f in a["findings"] for m in f.get("members", [])]
        members += [f for f in a["findings"] if f.get("instance_id")]
        runs[run] = {"name": config.RUNS[run], "lines": a["stats"]["lines"], "vms": a["stats"]["vms"], "alerts": len(a["findings"]),
                     "alert_titles": [f["title"] for f in a["findings"]], "vms_flagged": len(members), "set_aside": len(a["cleared"]),
                     "seconds_without_ai": round(seconds, 1), "same_answer_twice": key(a) == key(b),
                     "evidence_verified": sum(f["verified"] for f in a["findings"])}
        if run == "abnormal":
            flagged = {m["instance_id"] for m in members}
            detection = prf(len(flagged & labels), len(flagged - labels), len(labels - flagged))
            leads = [m["lead_time_s"] for m in members if m.get("lead_time_s") is not None]
        findings += a["findings"]

    df = graph.logs()
    vm = vm_checks.vm_table(df)
    b1 = vm_checks.baselines(vm[vm["source"] == "normal1"])
    held = vm[vm["source"] == "normal2"]
    live = vm_checks.live_alarms(held, b1, df.loc[df["source"] == "normal2", "timestamp"].max())
    return {"runs": runs, "detection": detection, "warning_seconds_before_vm_ready": spread(leads),
            "held_out_normal": {"vms": int(len(held)), "false_alarms": len(live)}}, findings


# ------------------------------------------------------------------ HDFS
def hdfs():
    t = time.time()
    state = {"use_ai": False}
    for node in [hdfs_graph.load, hdfs_graph.live_rules, hdfs_graph.early_model]:
        state.update(node(state))
    state.update(hdfs_graph.decide(state))
    blocks = state["blocks"]
    failed = set(blocks.loc[blocks["Label"] == "Fail", "BlockId"])
    by_type = {}
    for f in state["findings"]:
        by_type.setdefault(f["type"], {"title": f["title"], "alerts": 0, "blocks": set()})
        by_type[f["type"]]["alerts"] += 1
        by_type[f["type"]]["blocks"] |= set(f["blocks"])
    types = [{"title": v["title"], "alerts": v["alerts"], "blocks": len(v["blocks"]), "failed": len(v["blocks"] & failed),
              "precision": len(v["blocks"] & failed) / len(v["blocks"])} for v in by_type.values()]
    alerted = set().union(*(v["blocks"] for v in by_type.values()))
    detection = prf(len(alerted & failed), len(alerted - failed), len(failed - alerted))

    # how often did the early model speak before any error line / rule noticed that block?
    first_rule = state["rule_signals"].groupby("block")["time"].min()
    early = state["early_signals"].set_index("block")["time"]
    hits = [b for b in early.index if b in failed]
    ahead = [(first_rule[b] - early[b]).total_seconds() for b in hits if b in first_rule.index and first_rule[b] > early[b]]
    never = sum(b not in first_rule.index for b in hits)

    full = graph.analyse(use_ai=False, dataset="hdfs")
    seconds = time.time() - t
    again = graph.analyse(use_ai=False, dataset="hdfs")
    key = lambda r: [(f["detected_at"], f["headline"]) for f in r["findings"]]
    models = json.loads((hdfs_graph.OUT / "models.json").read_text())
    return {"period": [full["stats"]["start"], full["stats"]["end"]], "lines": full["stats"]["lines"], "blocks": full["stats"]["blocks"],
            "failed_blocks": len(failed), "alerts": len(full["findings"]), "detection": detection, "by_type": sorted(types, key=lambda x: -x["blocks"]),
            "early": {"seconds_after_creation": models["early_seconds"], "failed_blocks_flagged": len(hits),
                      "warned_before_any_rule": len(ahead), "never_seen_by_rules": never, "seconds_ahead_of_rules": spread(ahead)},
            "models": {k: models[k] for k in ["early", "catboost", "isolation_forest"]},
            "same_answer_twice": key(full) == key(again), "seconds_without_ai": round(seconds / 2, 1),
            "evidence_verified": sum(f["verified"] for f in full["findings"])}, full["findings"]


# ------------------------------------------------------------------ explanations
def judge(findings):
    from openai import OpenAI
    clients = [OpenAI(base_url=config.GROQ_BASE, api_key=k, timeout=40, max_retries=1) for k in explain.api_keys()]
    available = set()
    for c in clients:
        try:
            available = {m.id for m in c.models.list().data}
            break
        except Exception:
            continue
    model = next((m for m in JUDGES if m in available), None)
    if not model:
        return {"model": None, "scored": 0}
    marks, weak = [], []
    for i, f in enumerate(findings):
        e = f["explanation"]
        facts = {"what": f["headline"], "facts": f["facts"], "log_lines": [x["message"] for x in f["evidence"][:8]]}
        prompt = ("You are strictly grading an explanation of a log alert. Judge only against the DATA.\n"
                  f"DATA: {json.dumps(facts, default=str)}\n"
                  f"EXPLANATION: summary={e['summary']!r} likely_cause={e['likely_cause']!r} next_step={e['next_step']!r}\n"
                  "Score each from 1 (bad) to 5 (excellent): grounded = every claim is supported by the DATA, guesses are marked as guesses; "
                  "useful = the next step is concrete and relevant; clear = plain English a new engineer understands.\n"
                  'Reply with only JSON: {"grounded": n, "useful": n, "clear": n, "problem": "worst issue in under 15 words, or empty"}')
        extra = {"reasoning_effort": "low"} if "gpt-oss" in model else None
        for attempt in range(4):
            try:
                r = clients[(i + attempt) % len(clients)].chat.completions.create(
                    model=model, temperature=0, max_tokens=2500, extra_body=extra, messages=[{"role": "user", "content": prompt}])
                text = re.sub(r"<think>.*?</think>", "", r.choices[0].message.content or "", flags=re.S)
                ans = json.loads(re.findall(r"\{[^{}]*\}", text)[-1])
                mark = {k: min(5, max(1, int(ans[k]))) for k in ("grounded", "useful", "clear")}
                marks.append(mark)
                weak.append((sum(mark.values()), f["title"], str(ans.get("problem", ""))))
                break
            except Exception as err:
                print(f"  judge retry for {f['id']}: {type(err).__name__}")
                time.sleep(2 * (attempt + 1))
    out = {"model": model, "scored": len(marks), "of": len(findings)}
    for k in ("grounded", "useful", "clear"):
        out[k] = round(st.mean(m[k] for m in marks), 2) if marks else None
        out[k + "_4_or_more"] = sum(m[k] >= 4 for m in marks)
    out["weakest"] = [{"alert": t, "problem": p} for _, t, p in sorted(weak)[:3]]
    return out


def explanations(findings):
    """Fresh AI calls (empty cache), so timing and fallbacks are real."""
    saved, config.CACHE = config.CACHE, Path(tempfile.mkdtemp()) / "cache.json"
    try:
        t = time.time()
        copies = [{**f, "system": "HDFS storage cluster" if f["id"].startswith("H") else "OpenStack cloud"} for f in findings]
        done, notes = explain.explain_all(copies)
        seconds = time.time() - t
    finally:
        config.CACHE = saved
    return done, {"writer_model": notes["model"], "written": len(done), "by_ai": notes["from_ai"], "rejected_by_number_check": notes["rejected"],
                  "failed_calls_fell_back": notes["failed"], "seconds_total": round(seconds, 1)}


def main():
    t0 = time.time()
    print("Evaluating Agent 1 ...")
    os_result, os_findings = openstack()
    print("  OpenStack done")
    hd_result, hd_findings = hdfs()
    print("  HDFS done")
    # distinct findings only (ids repeat between OpenStack runs)
    for n, f in enumerate(os_findings, 1):
        f["id"] = f"O-{n:02d}"
    done, writing = explanations(os_findings + hd_findings)
    print("  explanations written, judging ...")
    result = {"created": time.strftime("%Y-%m-%d %H:%M"), "openstack": os_result, "hdfs": hd_result,
              "explanations": writing, "judge": judge(done)}
    OUT.write_text(json.dumps(result, indent=1, default=float), encoding="utf-8")

    o, h, w, j = os_result, hd_result, writing, result["judge"]
    d = o["detection"]
    print(f"\nOPENSTACK failure run: precision {d['precision']:.1%} recall {d['recall']:.1%} F1 {d['f1']:.3f} (tp {d['tp']} fp {d['fp']} fn {d['fn']})")
    print("  warning before VM ready (s):", o["warning_seconds_before_vm_ready"], "| held-out normal:", o["held_out_normal"])
    for r in o["runs"].values():
        print(f"  {r['name']}: {r['lines']:,} lines, {r['vms']} VMs, alerts {r['alerts']}, VMs flagged {r['vms_flagged']}, set aside {r['set_aside']}, "
              f"{r['seconds_without_ai']}s, repeatable {r['same_answer_twice']}, verified {r['evidence_verified']}  {r['alert_titles']}")
    d = h["detection"]
    print(f"\nHDFS test period: precision {d['precision']:.1%} recall {d['recall']:.1%} F1 {d['f1']:.3f} (tp {d['tp']} fp {d['fp']} fn {d['fn']}), "
          f"{h['alerts']} alerts, {h['seconds_without_ai']}s, repeatable {h['same_answer_twice']}, verified {h['evidence_verified']}")
    for t in h["by_type"]:
        print(f"  {t['title']:36s} alerts {t['alerts']:2d} blocks {t['blocks']:5d} failed {t['failed']:5d} precision {t['precision']:.1%}")
    print("  early:", h["early"])
    print("\nEXPLANATIONS:", w)
    print("JUDGE:", j)
    print(f"\nsaved {OUT}  ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
