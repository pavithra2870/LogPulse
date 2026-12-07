"""Paths and settings for the OpenStack pipeline. Change things here, not in the code."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

RAW_DIR = ROOT / "data" / "raw" / "openstack"
OUT_DIR = ROOT / "data" / "processed" / "openstack"                 # parquet outputs
DASH_DIR = OUT_DIR / "dashboard"                                    # JSON the API serves
TEMPLATE_DIR = ROOT / "backend" / "templates"

# raw file -> short "source" name. normal1/normal2 = normal operation, abnormal = failure-injection run
RAW_FILES = {
    "normal1": "openstack_normal1.log",
    "normal2": "openstack_normal2.log",
    "abnormal": "openstack_abnormal.log",
}
LABEL_FILE = "anomaly_labels.txt"

LOGHUB_TEMPLATES = TEMPLATE_DIR / "OpenStack_2k.log_templates.csv"
LOGHUB_2K_STRUCTURED = TEMPLATE_DIR / "OpenStack_2k.log_structured.csv"

# Published numbers we validate against (loghub README)
EXPECTED_TOTAL_LINES = 207_820
EXPECTED_LINES = {"normal1": 52_312, "normal2": 137_074, "abnormal": 18_434}

# Anomaly detection settings (all baselines are learned from NORMAL data only)
ROBUST_Z_INSTANCE = 5.0     # VM lifecycle step slower than this many robust std-devs -> anomaly
ROBUST_Z_MINUTE = 4.0       # per-minute metric above this -> anomalous minute
MIN_BASELINE_STD = 1e-6
MIN_SCALE_SECONDS = 0.5     # smallest "normal spread" for VM step durations
