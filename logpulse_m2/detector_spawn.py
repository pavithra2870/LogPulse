"""Detector A: the slow-spawn rule (no training, just a baseline from normal logs)."""
import numpy as np

from config import Z_THRESHOLD


def fit_baseline(vm):
    """Typical spawn time and normal spread, from the NORMAL logs only."""
    s = vm[vm.source != "abnormal"]["spawn_s"]
    med = s.median()
    scale = max(1.4826 * np.median(np.abs(s - med)), 0.1)   # robust standard deviation
    return med, scale


def score(vm, med, scale, z_threshold=Z_THRESHOLD):
    """Add z (how many sd slower than normal) and a_flag (True when z is above the threshold)."""
    vm = vm.copy()
    vm["z"] = (vm["spawn_s"] - med) / scale
    vm["a_flag"] = vm["z"] > z_threshold
    return vm
