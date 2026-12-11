"""Run the full data analysis pipeline:  python -m backend.data.run_pipeline

raw logs -> parse -> templates -> sessions -> metrics -> anomalies -> validation -> insights
Writes:
  data/processed/openstack/*.parquet          clean tables (for the team / further analysis)
  data/processed/openstack/dashboard/*.json   small summaries the API serves to the dashboard
"""
import json
import math
import time

import numpy as np
import pandas as pd

from . import analysis as A
from . import config, parse, templates, validate


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (pd.Timestamp,)):
        return None if pd.isna(o) else o.isoformat()
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        return None if math.isnan(o) or math.isinf(o) else round(float(o), 4)
    if isinstance(o, np.bool_):
        return bool(o)
    if o is pd.NA or o is pd.NaT:
        return None
    return o


def dump(name, obj):
    config.DASH_DIR.mkdir(parents=True, exist_ok=True)
    (config.DASH_DIR / f"{name}.json").write_text(json.dumps(_clean(obj), indent=1), encoding="utf-8")


def records(df):
    return df.astype(object).where(df.notna(), None).to_dict("records")


def step(msg, t0):
    print(f"  [{time.time() - t0:5.1f}s] {msg}")


def main():
    t0 = time.time()
    print("LogPulse pipeline - OpenStack")

    # 1-2 ingest + parse
    df, unparsed = parse.parse_lines(); step(f"ingested {len(df):,} lines", t0)
    df = parse.add_traceback_info(df)
    df = parse.add_structured_fields(df)
    df = templates.assign_templates(df); step("parsed fields + matched templates", t0)
    df = df.sort_values(["timestamp", "source", "line_no"]).reset_index(drop=True)
    labels = parse.load_labels()

    # 3 sessions + metrics
    sessions, canon_seq = A.build_sessions(df, labels)
    sessions, baselines = A.score_sessions(sessions)
    minutes = A.build_minute_metrics(df)
    minutes, minute_base = A.score_minutes(minutes)
    tpl = A.template_table(df)
    incidents = A.incident_table(df)
    step(f"{len(sessions):,} VM sessions, {len(minutes):,} minutes, {len(tpl)} templates, {len(incidents)} incidents", t0)

    # 4 anomalies
    episodes = A.minute_episodes(minutes, df)
    quiet, _ = A.silence_episodes(minutes, df)
    episodes = sorted(episodes + quiet, key=lambda e: (e["start"]))
    for i, e in enumerate(episodes):
        e["id"] = f"EP-{i + 1}"
    evaluation = A.evaluate(sessions)
    step(f"{int(sessions['flag_slow'].sum())} slow VMs, {len(episodes)} anomalous time episodes", t0)

    # 5 validation
    checks = validate.run_checks(df, unparsed, sessions, labels)
    n_fail = sum(c["status"] == "fail" for c in checks)
    step(f"validation: {sum(c['status'] == 'pass' for c in checks)} pass, "
         f"{sum(c['status'] == 'warn' for c in checks)} warn, {n_fail} fail", t0)

    # ---- write clean tables
    config.OUT_DIR.mkdir(parents=True, exist_ok=True)
    df.drop(columns=["has_context"]).to_parquet(config.OUT_DIR / "logs.parquet", index=False)
    sessions.to_parquet(config.OUT_DIR / "sessions.parquet", index=False)
    minutes.to_parquet(config.OUT_DIR / "metrics_minute.parquet", index=False)
    tpl.to_parquet(config.OUT_DIR / "templates.parquet", index=False)
    df.drop(columns=["raw"]).sample(1000, random_state=7).sort_values("timestamp").to_csv(config.OUT_DIR / "logs_sample.csv", index=False)

    # ---- dashboard JSON
    export_dashboard(df, sessions, canon_seq, baselines, minutes, minute_base, tpl, incidents, episodes, evaluation, checks, labels)
    step(f"wrote outputs to {config.OUT_DIR}", t0)
    if n_fail:
        print("  !! some validation checks FAILED - see quality.json")


def export_dashboard(df, s, canon_seq, base, minutes, mbase, tpl, incidents, episodes, evaluation, checks, labels):
    tdict = dict(zip(tpl["template_id"], tpl["template"]))
    normal = s[s["source"].isin(A.NORMAL_SOURCES)]

    # overview
    runs = []
    for src in config.RAW_FILES:
        d = df[df["source"] == src]
        runs.append({
            "source": src, "file": config.RAW_FILES[src],
            "kind": "failure-injection run" if src == "abnormal" else "normal operation",
            "start": d["timestamp"].min(), "end": d["timestamp"].max(),
            "hours": (d["timestamp"].max() - d["timestamp"].min()).total_seconds() / 3600,
            "lines": len(d), "vms": int(s["source"].eq(src).sum()),
            "levels": d["level"].value_counts().to_dict(),
            "lines_per_min": len(d) / max((d["timestamp"].max() - d["timestamp"].min()).total_seconds() / 60, 1),
        })
    dump("overview", {
        "dataset": "OpenStack (loghub) - nova cloud compute logs",
        "total_lines": len(df), "total_vms": len(s), "n_templates": int(tpl.shape[0]),
        "n_services": int(df["service"].nunique()), "n_components": int(df["component"].nunique()),
        "n_requests": int(df["request_id"].nunique()), "n_incidents": len(incidents),
        "lines_with_instance": float(df["instance_id"].notna().mean()),
        "levels": df["level"].value_counts().to_dict(),
        "runs": runs,
        "labels": {"strict": sorted(labels), "n_strict": len(labels), "n_loose": int(s["label_loose"].sum())},
    })

    # services & components
    svc = []
    for name, d in df.groupby("service"):
        svc.append({
            "service": name, "lines": len(d), "share": len(d) / len(df),
            "levels": d["level"].value_counts().to_dict(),
            "components": d["component"].value_counts().head(6).to_dict(),
            "top_templates": [{"template_id": k, "template": tdict[k], "count": int(v)} for k, v in d["template_id"].value_counts().head(5).items()],
        })
    comp = df.groupby(["service", "component"]).agg(lines=("raw", "size"),
                                                    warnings=("level", lambda x: int((x == "WARNING").sum())),
                                                    errors=("level", lambda x: int(x.isin(["ERROR", "CRITICAL"]).sum()))).reset_index()
    dump("services", {"services": svc, "components": records(comp.sort_values("lines", ascending=False))})

    # templates
    dump("templates", {"templates": records(tpl.drop(columns=["example"]).assign(example=tpl["example"].str.slice(0, 300)))})

    # timeline (per minute, per run)
    cols = ["source", "minute", "minutes_from_start", "lines", "warnings", "errors", "api_requests", "http_4xx", "http_5xx",
            "vm_builds", "api_p50", "api_p95", "nova-api", "nova-compute", "nova-scheduler", "minute_score", "minute_driver", "flag_minute"]
    dump("timeline", {"rows": records(minutes[cols]), "baseline": mbase, "threshold": config.ROBUST_Z_MINUTE})

    # latency + http
    api = df[df["resp_time"].notna()]
    lat = {}
    for src, d in api.groupby("source"):
        q = d["resp_time"].quantile([0.5, 0.9, 0.95, 0.99]).to_dict()
        lat[src] = {"n": len(d), "p50": q[0.5], "p90": q[0.9], "p95": q[0.95], "p99": q[0.99], "max": d["resp_time"].max()}
    bins = np.concatenate([np.arange(0, 1.0, 0.05), [1.0, 2.0, 5.0]])
    hist = {src: np.histogram(d["resp_time"].clip(upper=4.99), bins=bins)[0].tolist() for src, d in api.groupby("source")}
    status = api.groupby(["source", "http_status"]).size().unstack(fill_value=0)
    path = api.assign(endpoint=api["http_method"] + " " + api["http_path"].str.replace(r"[0-9a-f]{8}-[0-9a-f-]{27}|[0-9a-f]{32}", "{id}", regex=True)
                      .str.replace(r"\?.*$", "", regex=True))
    ep = path.groupby("endpoint").agg(requests=("raw", "size"), p95=("resp_time", lambda x: x.quantile(0.95)),
                                      errors_4xx=("http_status", lambda x: int(x.between(400, 499).sum())),
                                      errors_5xx=("http_status", lambda x: int(x.between(500, 599).sum()))).reset_index()
    dump("latency", {"by_source": lat, "hist_bins": bins.tolist(), "hist": hist,
                     "status": {str(c): status[c].to_dict() for c in status.columns},
                     "endpoints": records(ep.sort_values("requests", ascending=False).head(12))})

    # incidents (errors grouped)
    dump("incidents", {"incidents": incidents})

    # VM lifecycle (timings for every flagged or labelled VM)
    faulty = s[s["label_strict"].eq(1) | s["flag_slow"]]
    phases = []
    for name, a, b, label in A.LIFECYCLE_PHASES:
        phases.append({"phase": name, "from": a, "to": b, "label": label, "normal": base[name],
                       "faulty": faulty.set_index("instance_id")[name].to_dict()})
    dump("lifecycle", {
        "canonical_sequence": [{"template_id": t, "template": tdict.get(t, t)} for t in canon_seq.split()],
        "phases": phases,
        "steps": {k: base[k] for k in A.TOOK_STEPS},
        "canonical_share_normal": float(normal["is_canonical"].mean()),
    })

    # sessions (VMs) - one light row each
    scols = ["instance_id", "source", "start", "end", "n_lines", "n_warnings", "span_seconds",
             "claim", "claim_to_image", "image_to_boot", "boot_to_ready", "alive", "teardown",
             "build", "spawn", "destroy", "deallocate_network", "missing_events", "extra_events",
             "is_canonical", "complete_lifecycle", "anomaly_score", "worst_step", "flag_slow", "flag_sequence",
             "reason", "label_strict", "label_loose"]
    dump("sessions", {"rows": records(s[scols].sort_values("start")), "threshold": config.ROBUST_Z_INSTANCE})

    # anomalies (evidence included)
    inst_anoms = []
    for _, r in s[s["flag_slow"]].sort_values("anomaly_score", ascending=False).iterrows():
        lines = df[df["instance_id"] == r["instance_id"]][["timestamp", "service", "level", "template_id", "message"]]
        inst_anoms.append({"type": "slow_vm_lifecycle", "instance_id": r["instance_id"], "source": r["source"],
                           "time": r["start"], "score": r["anomaly_score"], "worst_step": r["worst_step"],
                           "reason": r["reason"], "label_strict": int(r["label_strict"]),
                           "severity": "high" if r["anomaly_score"] > 15 else "medium",
                           "evidence": records(lines.astype({"timestamp": str}))})
    dump("anomalies", {"instances": inst_anoms, "episodes": episodes,
                       "detectors": [
                           {"id": "slow_vm_lifecycle", "name": "Slow VM lifecycle step", "level": "VM",
                            "how": f"Time each VM step; flag if > {config.ROBUST_Z_INSTANCE:g} robust std-devs above normal VMs."},
                           {"id": "unusual_sequence", "name": "Unusual event sequence", "level": "VM",
                            "how": "Compare the VM's events with the normal boot path; flag missing or extra steps."},
                           {"id": "minute_spike", "name": "Per-minute spike", "level": "System",
                            "how": f"Per-minute errors, warnings, HTTP 4xx/5xx, API p95 latency; flag > {config.ROBUST_Z_MINUTE:g} robust std-devs above normal minutes, or any HTTP 5xx / CRITICAL."},
                           {"id": "traffic_drop", "name": "Traffic stopped", "level": "System",
                            "how": "API requests fall below 5% of the normal rate for 10+ minutes in a row - a silent failure spikes can't see."},
                       ]})
    dump("evaluation", evaluation)
    dump("quality", {"checks": checks})
    dump("insights", {"insights": build_insights(df, s, base, minutes, tpl, incidents, episodes, evaluation, labels)})


def build_insights(df, s, base, minutes, tpl, incidents, episodes, ev, labels):
    """Plain-English findings, every number computed from the data."""
    out = []

    def add(title, metric, link, detail):
        out.append({"title": title, "metric": metric, "link": link, "detail": detail})

    faulty, b = s[s["label_strict"].eq(1)], base["image_to_boot"]
    add("Failures slow down one step: disk image to VM start", f"{faulty['image_to_boot'].max() / b['median']:.1f}x slower", "lifecycle",
        f"The {len(faulty)} failed VMs took {faulty['image_to_boot'].min():.1f} to {faulty['image_to_boot'].max():.1f} seconds. Normal VMs take {b['median']:.1f}, and the slowest of all took {b['max']:.1f}. Every other step was normal.")
    st, lo = ev["label_strict"]["slow_lifecycle"], ev["label_loose"]
    add("A timing rule catches every real failure", f"{st['tp']} of {st['tp'] + st['fn']}", "anomalies",
        f"It raised {st['tp'] + st['fp']} alarms and {st['tp']} were labelled failures. The other VM was also slower than every normal VM and started between two labelled failures.")
    for q in [e for e in episodes if e["driver"] == "traffic_drop"]:
        add("The cloud went silent and nothing reported it", f"{q['minutes'] / 60:.1f} hours", "anomalies",
            f"Right after a login-service failure on 17 May, API requests fell from {q['api_per_min_before']:.0f} to {q['api_per_min_during']:.1f} per minute and no new VMs were created. The test workload ending would look the same.")
    crit = [i for i in incidents if i["level"] == "CRITICAL"]
    add("The login service fails at the same minute each day", "06:25", "anomalies",
        f"Both days, the API could not verify logins and returned HTTP 503. On 17 May, p95 response time rose to {minutes.loc[minutes['critical'].gt(0), 'api_p95'].max():.2f}s against a normal {minutes['api_p95'].median():.2f}s. The repeat time suggests a scheduled job.") if crit else None
    abn = df[df["source"].eq("abnormal")]
    add("The failure run contains no errors at all", "0 errors", "explore",
        f"It has {abn['level'].eq('WARNING').sum()} warnings, at the same rate as normal runs ({abn['level'].eq('WARNING').mean():.1%} of lines). Error counting would miss every failure.")
    add("Most 'abnormal' VMs are healthy", f"{len(labels)} of {lo['positives']}", "quality",
        f"Only {len(labels)} VMs in the failure run are confirmed failures. Treating all {lo['positives']} as failures lets a model that detects nothing score {lo['baseline_all_normal']['accuracy']:.1%} accuracy.")
    img = [i for i in incidents if "image_cache" in i["headline"]]
    if img:
        add("A background cleanup job keeps crashing", f"{len(img)} times", "anomalies",
            f"The image cache cleanup could not open a VM's disk file. These crashes produce {sum(i['n_lines'] for i in img)} of the {df['level'].isin(['ERROR', 'CRITICAL']).sum()} error lines, all during normal operation.")
    n = tpl[tpl["template_id"].eq("E42")].iloc[0]
    add("Almost all warnings are one harmless message", f"{n['count'] / df['level'].eq('WARNING').sum():.0%}", "explore",
        f"'Unknown base file' appears {n['count']:,} times, at the same rate in normal and failure runs. Filtering it leaves {df['level'].eq('WARNING').sum() - n['count']} warnings to read.")
    return out


if __name__ == "__main__":
    main()
