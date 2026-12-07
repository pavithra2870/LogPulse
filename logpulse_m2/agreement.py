"""Step 3: decide what counts as a real incident (normal spike vs real anomaly)."""
import numpy as np

from config import EXTREME_Z


def decide(vm, extreme=EXTREME_Z):
    """Incident when the spawn rule AND the per-VM Isolation Forest agree,
    or when the spawn time is extreme on its own. One weak signal alone = a spike."""
    vm = vm.copy()
    vm["incident"] = (vm.a_flag & vm.c_flag) | (vm.z >= extreme)
    vm["reason"] = np.select(
        [vm.a_flag & vm.c_flag, vm.z >= extreme, vm.a_flag & ~vm.c_flag, vm.c_flag & ~vm.a_flag],
        ["both detectors agree (spawn rule + per-VM Isolation Forest)",
         "one detector, extreme value",
         "slow spawn only (treated as spike)",
         "odd VM profile only (treated as spike)"],
        default="normal")
    return vm


def risk(z):
    return "HIGH" if z >= 15 else "MEDIUM" if z >= 6 else "LOW"
