"""Central list of every folder and file path used by LogPulse.

Secrets (API keys) stay in .env, never here. If your data folder lives somewhere else,
add DATA_DIR=<path> to .env (relative paths are from the project root).
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / ".env"


def _setting(name, default):
    """Value from the environment, else from .env, else the default."""
    if os.getenv(name):
        return os.environ[name]
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() == name and value.strip():
                return value.strip().strip("\"'")
    return default


DATA_DIR = ROOT / _setting("DATA_DIR", "data")

# ---------------------------------------------------------------- OpenStack
OPENSTACK_RAW = DATA_DIR / "raw" / "openstack"
OPENSTACK_LABELS = OPENSTACK_RAW / "anomaly_labels.txt"
OPENSTACK_OUT = DATA_DIR / "processed" / "openstack"
OPENSTACK_LOGS = OPENSTACK_OUT / "logs.parquet"
OPENSTACK_DASHBOARD = OPENSTACK_OUT / "dashboard"          # JSON files the dashboard shows

# ---------------------------------------------------------------- HDFS
HDFS_RAW = DATA_DIR / "external" / "HDFS_v1"
HDFS_LOG = HDFS_RAW / "HDFS.log"
HDFS_PREPROCESSED = HDFS_RAW / "preprocessed"              # loghub's block tables and labels
HDFS_OUT = DATA_DIR / "processed" / "hdfs"
HDFS_BLOCKS = HDFS_OUT / "blocks.parquet"
HDFS_EXPLORER_LINES = HDFS_OUT / "lines_explorer.parquet"
HDFS_DASHBOARD = HDFS_OUT / "dashboard"                    # JSON files the dashboard shows
HDFS_AGENT_OUT = HDFS_OUT / "agent"                        # trained models and replay data

# ---------------------------------------------------------------- live alert numbers
# Restart the backend after changing any of these.

# "alert at N" for each problem (blocks in 5 minutes).
# None = work it out from past logs and current traffic. A number = always use that number.
ALERT_AT = {
    "write_error": None,          # Errors while saving data
    "stalled_write": None,        # Backup copies missing
    "delete_error": None,         # Delete failed, data not found
    "unexpected_copy": None,      # Extra copies nobody expected
    "empty_packet": None,         # Empty data received
    "copy_failed": None,          # Copying to another server failed
    "predicted_failure": None,    # New data likely to fail
}
ALERT_MIN_COUNT = 10              # a worked-out "alert at" is never lower than this
ALERT_MARGIN = 1.2                # open an incident at 1.2 x "alert at" ...
ALERT_SUSTAIN_S = 120             # ... or after staying at "alert at" for this many seconds
CLEANUP_DELETES_PER_MIN = 3000    # this many delete requests in one minute = mass cleanup

# ---------------------------------------------------------------- agent and project assets
AI_CACHE = OPENSTACK_OUT / "agent_ai_cache.json"           # saved AI explanations
TEMPLATE_DIR = ROOT / "backend" / "templates"              # loghub log templates
FIGURES_DIR = ROOT / "figures"
FRONTEND_PUBLIC = ROOT / "frontend" / "public"
