"""Step 4: how early could we have warned? (lead time, in seconds)"""
import numpy as np
import pandas as pd

from config import Z_THRESHOLD


def lifecycle(df):
    """Per VM: when image creation started and when the spawn finished."""
    d = df.dropna(subset=["instance_id"])
    start = d[d.content.str.contains("Creating image", na=False)].groupby("instance_id").timestamp.min()
    done = d[d.content.str.contains("Instance spawned successfully", na=False)].groupby("instance_id").timestamp.min()
    t = pd.DataFrame({"t_start": start, "t_done": done}).dropna()
    t["elapsed_s"] = (t.t_done - t.t_start).dt.total_seconds()
    return t


def add_lead_time(vm, life, normal_ids):
    """Alarm fires once a VM has been spawning longer than normal median + z*sd.
    lead_time_s = how many seconds before the spawn finished that alarm would fire."""
    n = life.loc[life.index.isin(normal_ids), "elapsed_s"]
    med = n.median()
    sd = max(1.4826 * np.median(np.abs(n - med)), 0.1)
    alarm_at = med + Z_THRESHOLD * sd
    vm = vm.merge(life[["elapsed_s"]], left_on="instance_id", right_index=True, how="left")
    vm["alarm_at_s"] = alarm_at
    vm["lead_time_s"] = (vm["elapsed_s"] - alarm_at).clip(lower=0)
    normal_over = int((n > alarm_at).sum())
    return vm, alarm_at, normal_over
