"""Step 6: honest scoring and robustness checks."""
import numpy as np

import detector_iforest as iforest
from config import VM_FEATURES, Z_THRESHOLD


def metrics(flag, y):
    tp = int((flag & y).sum()); fp = int((flag & ~y).sum()); fn = int((~flag & y).sum())
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return dict(caught=tp, total=int(y.sum()), false_alarms=fp, missed=fn,
                precision=round(p, 2), recall=round(r, 2), f1=round(f1, 2))


def scoreboard(vt):
    y = vt.labelled.values
    return {"Final (both must agree)": metrics(vt.incident.values, y),
            "Spawn rule alone": metrics(vt.a_flag.values, y),
            "VM Isolation Forest alone": metrics(vt.c_flag.values, y)}


def ablation(vm):
    """Which features does the VM Isolation Forest really need?"""
    train, test = vm[vm.source != "abnormal"], vm[vm.source == "abnormal"]
    sets = {"all features": VM_FEATURES,
            "no spawn/build (duration + gap kept)": ["duration", "max_gap", "vm_lines", "vm_warnings"],
            "no timing at all (lines + warnings only)": ["vm_lines", "vm_warnings"]}
    return {name: metrics(iforest.fit_score(train, test, f)[1], test.labelled.values)
            for name, f in sets.items()}


def held_out_normal(vm):
    """Train on normal1 only, count false alarms on normal2 (which has no anomalies)."""
    n1, n2 = vm[vm.source == "normal1"], vm[vm.source == "normal2"]
    med = n1.spawn_s.median()
    sc = max(1.4826 * np.median(np.abs(n1.spawn_s - med)), 0.1)
    rule = ((n2.spawn_s - med) / sc > Z_THRESHOLD).values
    iso = iforest.fit_score(n1, n2, VM_FEATURES)[1]
    return {"vms_tested": len(n2), "spawn_rule_flags": int(rule.sum()),
            "iforest_flags": int(iso.sum()), "both_agree_flags": int((rule & iso).sum())}
