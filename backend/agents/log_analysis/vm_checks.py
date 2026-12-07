"""VM checks: the slow-start rule, Isolation Forest second opinion and decision step
(from logpulse_m2), plus a live alarm that also catches VMs that never finish starting.

Every alert is raised using only what had been logged by that moment. "Normal" is learned
from the normal runs only. Labels are never used here.
"""
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from . import config

IMAGE, STARTED, READY = "E3", "E22", "E9"      # Creating image / VM Started / Instance spawned


def _robust(s):
    med = float(s.median())
    return med, max(1.4826 * float((s - med).abs().median()), 0.1)


def vm_table(df):
    """One row per VM: milestones, reported times and the Isolation Forest features."""
    d = df[df["instance_id"].notna()].sort_values("timestamp").copy()
    d["gap"] = d.groupby("instance_id")["timestamp"].diff().dt.total_seconds()
    d["spawn_s"] = d["step_seconds"].where(d["step_name"] == "spawn")
    d["build_s"] = d["step_seconds"].where(d["step_name"] == "build")
    d["warn"] = d["level"].eq("WARNING")
    vm = d.groupby("instance_id").agg(
        source=("source", "first"), first_seen=("timestamp", "min"), last_seen=("timestamp", "max"),
        vm_lines=("message", "size"), vm_warnings=("warn", "sum"), max_gap=("gap", "max"),
        spawn_s=("spawn_s", "max"), build_s=("build_s", "max"))
    for name, tid in [("t_image", IMAGE), ("t_started", STARTED), ("t_ready", READY)]:
        vm[name] = d[d["template_id"] == tid].groupby("instance_id")["timestamp"].min()
    vm["duration"] = (vm["last_seen"] - vm["first_seen"]).dt.total_seconds()
    vm["max_gap"] = vm["max_gap"].fillna(0)
    vm["boot_s"] = (vm["t_started"] - vm["t_image"]).dt.total_seconds()
    vm["ready_s"] = (vm["t_ready"] - vm["t_image"]).dt.total_seconds()
    return vm.reset_index()


def baselines(vm):
    n = vm[vm["source"].isin(config.NORMAL)]
    spawn_med, spawn_sd = _robust(n["spawn_s"].dropna())
    ready_med, ready_sd = _robust(n["ready_s"].dropna())
    return {
        "spawn_median": spawn_med, "spawn_sd": spawn_sd,
        "boot_median": float(n["boot_s"].median()), "boot_max": float(n["boot_s"].max()),
        "boot_alarm": float(n["boot_s"].max()) + config.BOOT_MARGIN_S,
        "ready_median": ready_med, "ready_alarm": ready_med + config.Z_SLOW * ready_sd,
        "normal_vms": int(len(n)),
    }


def live_alarms(vm, base, run_end):
    """When would an alarm have fired while the VM was still starting?"""
    out = []
    for r in vm.itertuples():
        if pd.isna(r.t_image):
            continue
        options = []
        for done, limit, what in [(r.t_started, base["boot_alarm"], "had not started"),
                                  (r.t_ready, base["ready_alarm"], "was still not ready")]:
            due = r.t_image + pd.Timedelta(seconds=limit)
            if due <= run_end and (pd.isna(done) or done > due):
                options.append((due, limit, what))
        if options:
            due, limit, what = min(options)
            out.append({"instance_id": r.instance_id, "detected_at": due, "waited_s": limit, "what": what})
    return out


def second_opinion(vm, run):
    """Isolation Forest trained on normal VMs. Lower score = more unusual."""
    complete = vm.dropna(subset=["spawn_s", "build_s"])
    train = complete[complete["source"].isin(config.NORMAL)]
    test = complete[complete["source"] == run]
    model = IsolationForest(n_estimators=config.IF_TREES, random_state=config.SEED).fit(train[config.VM_FEATURES])
    cut = np.quantile(model.decision_function(train[config.VM_FEATURES]), config.IF_QUANTILE)
    scores = model.decision_function(test[config.VM_FEATURES])
    return {i: (float(s), bool(s < cut)) for i, s in zip(test["instance_id"], scores)}


def check(df, run):
    """Return candidate VM findings for one run."""
    vm = vm_table(df)
    base = baselines(vm)
    rows = vm[vm["source"] == run]
    run_end = df.loc[df["source"] == run, "timestamp"].max()
    alarms = {a["instance_id"]: a for a in live_alarms(rows, base, run_end)}
    forest = second_opinion(vm, run)

    candidates = []
    for r in rows.itertuples():
        z = (r.spawn_s - base["spawn_median"]) / base["spawn_sd"] if pd.notna(r.spawn_s) else None
        odd_score, odd = forest.get(r.instance_id, (None, False))
        alarm = alarms.get(r.instance_id)
        slow_rule = z is not None and z > config.Z_SLOW
        if not (alarm or slow_rule or odd):
            continue
        candidates.append({"kind": "vm", "instance_id": r.instance_id, "z": z, "forest_score": odd_score,
                           "forest_flag": odd, "slow_rule": slow_rule, "alarm": alarm,
                           "finished": pd.notna(r.t_ready), "t_image": r.t_image, "t_ready": r.t_ready,
                           "first_seen": r.first_seen, "spawn_s": r.spawn_s, "boot_s": r.boot_s, "ready_s": r.ready_s})
    return candidates, base, int(len(rows))
