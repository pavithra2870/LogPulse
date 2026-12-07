"""Steps 3-5: sessions, metrics, early anomaly detection, evidence.

Rule for every detector: the "normal" baseline is learned ONLY from the normal
runs (normal1 + normal2). The abnormal run is never used to set thresholds.
"""
import numpy as np
import pandas as pd

from . import config

NORMAL_SOURCES = ["normal1", "normal2"]

# VM lifecycle: (name, from_template, to_template, plain-English label)
LIFECYCLE_PHASES = [
    ("claim", "E1", "E2", "Resource claim (memory/disk/cpu)"),
    ("claim_to_image", "E2", "E3", "Claim done -> start creating disk image"),
    ("image_to_boot", "E3", "E22", "Create disk image -> VM started on hypervisor"),
    ("boot_to_ready", "E22", "E9", "VM started -> spawned successfully (network plugged)"),
    ("alive", "E9", "E11", "Running -> terminate requested"),
    ("teardown", "E11", "E8", "Terminate -> instance destroyed"),
]
TOOK_STEPS = ["build", "spawn", "destroy", "deallocate_network"]
SCORED_FEATURES = ["build", "spawn", "image_to_boot", "boot_to_ready"]


# ---------------------------------------------------------------- helpers
def robust_stats(s, min_scale=0.0):
    """Median + MAD based 'normal range'. min_scale stops tiny wobbles in very
    stable metrics (e.g. a step that always takes 0.04s) from looking like outliers."""
    s = pd.Series(s).dropna()
    med = float(s.median()) if len(s) else np.nan
    mad = float((s - med).abs().median()) if len(s) else np.nan
    scale = 1.4826 * mad
    if not scale or np.isnan(scale) or scale < config.MIN_BASELINE_STD:
        scale = float(s.std()) if len(s) > 1 and s.std() > 0 else 1.0
    scale = max(scale, min_scale)
    return {"median": med, "scale": scale,
            "p95": float(s.quantile(0.95)) if len(s) else np.nan,
            "p99": float(s.quantile(0.99)) if len(s) else np.nan,
            "max": float(s.max()) if len(s) else np.nan, "n": int(len(s))}


def rz(x, st):
    return (x - st["median"]) / st["scale"]


def scores(y_true, y_pred):
    y_true, y_pred = np.asarray(y_true, bool), np.asarray(y_pred, bool)
    tp = int((y_true & y_pred).sum()); fp = int((~y_true & y_pred).sum())
    fn = int((y_true & ~y_pred).sum()); tn = int((~y_true & ~y_pred).sum())
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": prec, "recall": rec,
            "f1": f1, "accuracy": (tp + tn) / len(y_true)}


# ---------------------------------------------------------------- sessions
def build_sessions(df, strict_labels):
    inst = df[df["instance_id"].notna()].sort_values(["timestamp", "line_no"])
    g = inst.groupby("instance_id", sort=False)
    s = g.agg(
        source=("source", lambda x: x.mode().iat[0]),
        sources=("source", lambda x: ",".join(sorted(set(x)))),
        start=("timestamp", "min"),
        end=("timestamp", "max"),
        n_lines=("raw", "size"),
        n_warnings=("level", lambda x: int((x == "WARNING").sum())),
        n_requests=("request_id", "nunique"),
    )
    s["event_sequence"] = g["template_id"].apply(lambda x: " ".join(x))
    s["n_event_types"] = g["template_id"].nunique()
    s["span_seconds"] = (s["end"] - s["start"]).dt.total_seconds()

    first = inst.groupby(["instance_id", "template_id"])["timestamp"].min().unstack()
    for name, a, b, _ in LIFECYCLE_PHASES:
        if a in first and b in first:
            s[name] = (first[b] - first[a]).dt.total_seconds().reindex(s.index)
        else:
            s[name] = np.nan
    took = inst[inst["step_name"].notna()].pivot_table(
        index="instance_id", columns="step_name", values="step_seconds", aggfunc="max")
    for c in TOOK_STEPS:
        s[c] = took[c].reindex(s.index) if c in took else np.nan

    # canonical (most common) normal event-set: used to spot missing / extra steps
    normal = s[s["source"].isin(NORMAL_SOURCES)]
    canon_seq = normal["event_sequence"].mode().iat[0]
    canon_set = set(canon_seq.split())
    s["missing_events"] = s["event_sequence"].apply(lambda q: " ".join(sorted(canon_set - set(q.split()))))
    s["extra_events"] = s["event_sequence"].apply(lambda q: " ".join(sorted(set(q.split()) - canon_set)))
    s["is_canonical"] = s["event_sequence"].eq(canon_seq)

    s["label_strict"] = s.index.isin(strict_labels).astype(int)       # 4 VMs named in anomaly_labels.txt
    s["label_loose"] = s["source"].eq("abnormal").astype(int)          # every VM in the abnormal run
    s.index.name = "instance_id"
    return s.reset_index(), canon_seq


def score_sessions(s):
    """Detector A: 'slow lifecycle step' (robust z vs normal VMs).
       Detector B: 'unusual sequence' (missing/extra steps vs the normal boot path)."""
    normal = s[s["source"].isin(NORMAL_SOURCES)]
    feats = list(dict.fromkeys(SCORED_FEATURES + [p[0] for p in LIFECYCLE_PHASES] + TOOK_STEPS))
    baselines = {f: robust_stats(normal[f], min_scale=config.MIN_SCALE_SECONDS) for f in feats}
    zcols = []
    for f in SCORED_FEATURES:
        s[f"z_{f}"] = rz(s[f], baselines[f]); zcols.append(f"z_{f}")
    z = s[zcols]
    s["anomaly_score"] = z.max(axis=1, skipna=True)
    has_z = z.notna().any(axis=1)
    s["worst_step"] = z.fillna(-np.inf).idxmax(axis=1).where(has_z).str.replace("z_", "", regex=False)
    s["flag_slow"] = s["anomaly_score"].gt(config.ROBUST_Z_INSTANCE)
    s["flag_sequence"] = s["missing_events"].ne("") | s["extra_events"].ne("")
    s["complete_lifecycle"] = s[["build", "destroy"]].notna().all(axis=1)

    def reason(r):
        if not r["flag_slow"]:
            return ""
        f = r["worst_step"]; b = baselines[f]
        name = {"image_to_boot": "Disk image to VM start", "boot_to_ready": "VM start to ready"}.get(f, f.capitalize())
        return f"{name} took {r[f]:.1f}s. Normal VMs take {b['median']:.1f}s, and the slowest took {b['max']:.1f}s."
    s["reason"] = s.apply(reason, axis=1)
    return s, baselines


def evaluate(s):
    """How well do the simple detectors match each label version?"""
    out = {}
    for label in ["label_strict", "label_loose"]:
        y = s[label].astype(bool)
        out[label] = {
            "positives": int(y.sum()), "total": int(len(y)),
            "baseline_all_normal": scores(y, np.zeros(len(y), bool)),
            "slow_lifecycle": scores(y, s["flag_slow"]),
            "unusual_sequence": scores(y, s["flag_sequence"]),
            "either": scores(y, s["flag_slow"] | s["flag_sequence"]),
        }
    return out


# ---------------------------------------------------------------- per-minute metrics
def build_minute_metrics(df):
    d = df.assign(minute=df["timestamp"].dt.floor("min"))
    d["is_warn"] = d["level"].eq("WARNING")
    d["is_err"] = d["level"].isin(["ERROR", "CRITICAL"]) & ~d["is_traceback_line"]
    d["is_crit"] = d["level"].eq("CRITICAL")
    d["is_api"] = d["resp_time"].notna()
    d["is_4xx"] = d["http_status"].between(400, 499).fillna(False)
    d["is_5xx"] = d["http_status"].between(500, 599).fillna(False)
    d["vm_start"] = d["template_id"].eq("E1")
    g = d.groupby(["source", "minute"])
    m = g.agg(lines=("raw", "size"), warnings=("is_warn", "sum"), errors=("is_err", "sum"), critical=("is_crit", "sum"),
              api_requests=("is_api", "sum"), http_4xx=("is_4xx", "sum"), http_5xx=("is_5xx", "sum"),
              vm_builds=("vm_start", "sum"),
              api_p50=("resp_time", "median"),
              api_p95=("resp_time", lambda x: x.quantile(0.95) if x.notna().any() else np.nan))
    for svc in sorted(d["service"].unique()):
        m[svc] = d[d["service"].eq(svc)].groupby(["source", "minute"]).size().reindex(m.index, fill_value=0)
    m = m.reset_index()
    m["minutes_from_start"] = m.groupby("source")["minute"].transform(lambda x: (x - x.min()).dt.total_seconds() / 60)
    return m


def score_minutes(m):
    """Detector C: per-minute spikes vs the normal-run baseline."""
    metrics = ["lines", "warnings", "errors", "http_4xx", "http_5xx", "api_p95"]
    normal = m[m["source"].isin(NORMAL_SOURCES)]
    base = {k: robust_stats(normal[k], min_scale=(0.05 if k == "api_p95" else 1.0)) for k in metrics}
    zc = []
    for k in metrics:
        m[f"z_{k}"] = rz(m[k], base[k]); zc.append(f"z_{k}")
    m["minute_score"] = m[zc].max(axis=1)
    m["minute_driver"] = m[zc].idxmax(axis=1).str.replace("z_", "", regex=False)
    hard = m["http_5xx"].gt(0) | m["critical"].gt(0)          # server errors / CRITICAL are always worth a look
    m["flag_minute"] = m["minute_score"].gt(config.ROBUST_Z_MINUTE) | hard
    m.loc[hard & m["minute_score"].le(config.ROBUST_Z_MINUTE), "minute_driver"] = "http_5xx"
    return m, base


def minute_episodes(m, df):
    """Group consecutive flagged minutes into episodes with evidence lines."""
    eps = []
    f = m[m["flag_minute"]].sort_values(["source", "minute"])
    for src, grp in f.groupby("source"):
        gap = grp["minute"].diff().dt.total_seconds().fillna(0).gt(120).cumsum()
        for _, e in grp.groupby(gap):
            start, end = e["minute"].min(), e["minute"].max() + pd.Timedelta(minutes=1)
            win = df[(df["source"] == src) & (df["timestamp"] >= start) & (df["timestamp"] < end)]
            hot = win[win["level"].isin(["WARNING", "ERROR", "CRITICAL"]) | win["http_status"].ge(500).fillna(False)]
            hot = hot[~hot["is_traceback_line"]]
            top = hot["template"].value_counts().head(3)
            eps.append({
                "id": f"EP-{len(eps) + 1}", "source": src,
                "start": start.isoformat(), "end": end.isoformat(),
                "minutes": int(len(e)), "peak_score": round(float(e["minute_score"].max()), 1),
                "driver": e.loc[e["minute_score"].idxmax(), "minute_driver"],
                "services": sorted(hot["service"].unique().tolist()),
                "top_templates": [{"template": t, "count": int(c)} for t, c in top.items()],
                "evidence": hot.head(8)[["timestamp", "service", "level", "message"]].astype(str).to_dict("records"),
            })
    return eps


def silence_episodes(m, df, min_minutes=10, frac=0.05):
    """Detector D: traffic stops. API requests fall below 5% of the normal median
    for at least `min_minutes` in a row (a 'silent' failure that spike detectors miss)."""
    normal_med = float(m.loc[m["source"].isin(NORMAL_SOURCES), "api_requests"].median())
    eps = []
    for src, g in m.sort_values("minute").groupby("source"):
        low = g["api_requests"].le(normal_med * frac)
        run_id = (low != low.shift()).cumsum()
        for _, r in g[low].groupby(run_id[low]):
            if len(r) < min_minutes:
                continue
            start, end = r["minute"].min(), r["minute"].max() + pd.Timedelta(minutes=1)
            before = g[(g["minute"] < start) & (g["minute"] >= start - pd.Timedelta(minutes=60))]
            prev = df[(df["source"] == src) & (df["timestamp"] < start) & (df["timestamp"] >= start - pd.Timedelta(minutes=2))]
            hot = prev[prev["level"].isin(["WARNING", "ERROR", "CRITICAL"]) | prev["http_status"].ge(500).fillna(False)]
            hot = hot[~hot["is_traceback_line"] & ~hot["template_id"].eq("E42")]
            eps.append({
                "source": src, "start": start.isoformat(), "end": end.isoformat(), "minutes": int(len(r)),
                "driver": "traffic_drop", "peak_score": 0.0,
                "api_per_min_before": float(before["api_requests"].mean()) if len(before) else None,
                "api_per_min_during": float(r["api_requests"].mean()),
                "vm_builds_before": float(before["vm_builds"].mean()) if len(before) else None,
                "vm_builds_during": float(r["vm_builds"].mean()),
                "services": ["nova-api"],
                "top_templates": [{"template": t, "count": int(c)} for t, c in hot["template"].value_counts().head(3).items()],
                "evidence": hot.head(8)[["timestamp", "service", "level", "message"]].astype(str).to_dict("records"),
            })
    return eps, normal_med


# ---------------------------------------------------------------- tables for the dashboard
def template_table(df):
    src_lines = df["source"].value_counts()
    t = df.groupby(["template_id", "template", "template_origin"]).agg(
        count=("raw", "size"),
        level=("level", lambda x: x.mode().iat[0]),
        service=("service", lambda x: x.mode().iat[0]),
        example=("message", "first"),
    ).reset_index()
    by_src = df.groupby(["template_id", "source"]).size().unstack(fill_value=0)
    for src in config.RAW_FILES:
        t[f"n_{src}"] = t["template_id"].map(by_src.get(src, pd.Series(dtype=int))).fillna(0).astype(int)
    n_norm = src_lines[NORMAL_SOURCES].sum()
    t["rate_normal_per_10k"] = (t["n_normal1"] + t["n_normal2"]) / n_norm * 1e4
    t["rate_abnormal_per_10k"] = t["n_abnormal"] / src_lines["abnormal"] * 1e4
    t["abnormal_vs_normal"] = (t["rate_abnormal_per_10k"] + 0.5) / (t["rate_normal_per_10k"] + 0.5)
    t["only_in_abnormal"] = t["n_abnormal"].gt(0) & t["rate_normal_per_10k"].eq(0)
    return t.sort_values("count", ascending=False)


def incident_table(df):
    e = df[df["incident_id"].notna()]
    rows = []
    for iid, g in e.groupby("incident_id"):
        g = g.sort_values("line_no")
        head = g[~g["is_traceback_line"]]
        tb = g[g["is_traceback_line"] & g["message"].str.strip().ne("")]
        rows.append({
            "incident_id": iid, "source": g["source"].iat[0], "timestamp": g["timestamp"].iat[0].isoformat(),
            "service": g["service"].iat[0], "component": g["component"].iat[0], "level": g["level"].iat[0],
            "headline": (head["message"].iat[0] if len(head) else g["message"].iat[0]),
            "exception": (tb["message"].iat[-1].strip() if len(tb) else ""),
            "n_lines": int(len(g)), "template_id": (head["template_id"].iat[0] if len(head) else "TB"),
            "lines": g["raw"].head(40).tolist(),
        })
    return sorted(rows, key=lambda r: r["timestamp"])
