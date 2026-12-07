"""System checks: login failures, traffic going quiet, slow API minutes, repeating errors.
Each finding is time-stamped with the moment the agent could first have known."""
import pandas as pd

from backend.data import analysis as A

from . import config


def lines(d, n=6):
    return [{"time": str(r.timestamp)[:23], "level": r.level, "message": r.message[:220]} for r in d.head(n).itertuples()]


def check(df, run):
    d = df[df["source"] == run].sort_values("timestamp")
    minutes = A.build_minute_metrics(df)
    normal = minutes[minutes["source"].isin(config.NORMAL)]
    out = []

    # 1. login (identity) service failure: known the moment the CRITICAL line is written
    crit = d[(d["level"] == "CRITICAL") & d["message"].str.contains("validate token", na=False)]
    for r in crit.itertuples():
        near = d[(d["timestamp"] >= r.timestamp - pd.Timedelta(seconds=60)) & (d["timestamp"] <= r.timestamp)]
        hot = near[near["level"].isin(["ERROR", "CRITICAL", "WARNING"]) & ~near["template_id"].eq("E42") | near["http_status"].ge(500).fillna(False)]
        out.append({"kind": "auth", "type": "login_failure", "title": "Login service failed", "entity": "Identity service",
                    "severity": "high", "detected_at": r.timestamp,
                    "facts": {"http_5xx_in_last_minute": int(near["http_status"].ge(500).sum()), "service": r.service},
                    "evidence": lines(hot), "detectors": ["CRITICAL authentication error"]})

    # 2. traffic goes quiet: known after QUIET_MINUTES quiet minutes
    usual = float(normal["api_requests"].median())
    m = minutes[minutes["source"] == run].sort_values("minute")
    quiet = m["api_requests"].le(usual * config.QUIET_FRACTION)
    for _, g in m[quiet].groupby((quiet != quiet.shift()).cumsum()[quiet]):
        if len(g) < config.QUIET_MINUTES:
            continue
        start = g["minute"].min()
        first = g.head(config.QUIET_MINUTES)
        before = m[(m["minute"] < start) & (m["minute"] >= start - pd.Timedelta(minutes=60))]
        around = d[(d["timestamp"] >= start - pd.Timedelta(minutes=2)) & (d["timestamp"] < start)]
        hot = around[around["level"].isin(["ERROR", "CRITICAL"])]
        out.append({"kind": "quiet", "type": "traffic_stopped", "title": "The cloud went quiet", "entity": "API traffic",
                    "severity": "high", "detected_at": start + pd.Timedelta(minutes=config.QUIET_MINUTES),
                    "facts": {"requests_per_min_before": round(float(before["api_requests"].mean()), 1),
                              "requests_per_min_now": round(float(first["api_requests"].mean()), 1),
                              "quiet_since": str(start)[:16], "minutes_quiet_when_detected": config.QUIET_MINUTES},
                    "evidence": lines(hot), "detectors": ["traffic drop"]})

    # 3. slow API minute: known when the minute ends
    base = A.robust_stats(normal["api_p95"], min_scale=0.05)
    for r in m[(m["api_p95"] - base["median"]) / base["scale"] > config.SLOW_API_Z].itertuples():
        win = d[(d["timestamp"] >= r.minute) & (d["timestamp"] < r.minute + pd.Timedelta(minutes=1)) & d["resp_time"].notna()]
        out.append({"kind": "latency", "type": "slow_requests", "title": "API requests became slow", "entity": "API",
                    "severity": "medium", "detected_at": r.minute + pd.Timedelta(minutes=1),
                    "facts": {"p95_seconds": round(float(r.api_p95), 2), "normal_p95_seconds": round(base["median"], 2),
                              "requests_in_minute": int(r.api_requests)},
                    "evidence": lines(win.sort_values("resp_time", ascending=False), 4), "detectors": ["latency spike"]})

    # 4. the same background error again and again: one finding, raised the second time
    err = d[(d["level"] == "ERROR") & ~d["is_traceback_line"] & d["message"].str.contains("image_cache_manager", na=False)]
    if len(err) >= 2:
        tb = d[d["incident_id"].isin([err["incident_id"].iat[0]]) & d["is_traceback_line"] & d["message"].str.strip().ne("")]
        out.append({"kind": "recurring", "type": "recurring_error", "title": "A cleanup job keeps crashing", "entity": "Image cache cleanup",
                    "severity": "low", "detected_at": err["timestamp"].iat[1],
                    "facts": {"times_seen_so_far": 2, "first_time": str(err["timestamp"].iat[0])[:16],
                              "exception": tb["message"].iat[-1].strip()[:160] if len(tb) else ""},
                    "evidence": lines(err, 2), "detectors": ["repeated error"]})
    return out, minutes
