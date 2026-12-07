"""Step 2: turn raw log lines into numbers a detector can use."""
import pandas as pd


def make_windows(df):
    """One row per (source, minute): traffic volume, warnings, API time, spawn time, new VMs."""
    df = df.copy()
    df["minute"] = df["timestamp"].dt.floor("min")
    df["is_warn"] = (df["level"] == "WARNING").astype(int)
    df["is_claim"] = df["content"].str.contains("Attempting claim", na=False).astype(int)
    w = df.groupby(["source", "minute"]).agg(
        lines=("content", "size"), warnings=("is_warn", "sum"),
        api_mean=("api_time_s", "mean"), spawn_max=("spawn_s", "max"),
        new_vms=("is_claim", "sum")).reset_index()
    w[["api_mean", "spawn_max"]] = w[["api_mean", "spawn_max"]].fillna(0)
    return w


def make_vm_table(df, labels):
    """One row per VM: spawn/build time, total duration, longest gap, line count, warnings."""
    d = df.dropna(subset=["instance_id"]).sort_values("timestamp").copy()
    d["gap"] = d.groupby("instance_id")["timestamp"].diff().dt.total_seconds()
    d["is_warn"] = (d["level"] == "WARNING").astype(int)
    vm = d.groupby(["source", "instance_id"]).agg(
        first_seen=("timestamp", "min"), last_seen=("timestamp", "max"),
        vm_lines=("content", "size"), vm_warnings=("is_warn", "sum"),
        max_gap=("gap", "max"), spawn_s=("spawn_s", "max"), build_s=("build_s", "max")).reset_index()
    vm = vm.dropna(subset=["spawn_s", "build_s"])          # complete lifecycles only
    vm["duration"] = (vm.last_seen - vm.first_seen).dt.total_seconds()
    vm["max_gap"] = vm["max_gap"].fillna(0)
    vm["labelled"] = vm.instance_id.isin(labels)
    vm["minute"] = vm.last_seen.dt.floor("min")
    return vm
