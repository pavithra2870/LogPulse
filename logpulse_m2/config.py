"""All settings in one place. Change numbers here, not inside the other files."""

UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"

Z_THRESHOLD = 6.0      # a VM is "slow" when its spawn time is this many robust sd above normal
EXTREME_Z = 15.0       # a z-score this high is enough to raise an incident on its own
IF_QUANTILE = 0.01     # Isolation Forest flags the 1% most unusual of the normal data
N_TREES = 300
SEED = 0

# Per-minute traffic features (used only as context for each finding)
WINDOW_FEATURES = ["lines", "warnings", "api_mean", "spawn_max", "new_vms"]

# Per-VM features (used by the per-VM Isolation Forest)
VM_FEATURES = ["spawn_s", "build_s", "duration", "max_gap", "vm_lines", "vm_warnings"]

RECOMMENDED_ACTION = ("Check hypervisor load and image/disk I/O on this compute node; "
                      "hold new VM placements there until spawn time recovers.")
