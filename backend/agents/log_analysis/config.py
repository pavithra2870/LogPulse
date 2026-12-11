"""All Agent 1 settings in one place."""
from backend.data import config as data_config

ROOT = data_config.ROOT
LOGS = data_config.OUT_DIR / "logs.parquet"            # produced by the data analysis pipeline
CACHE = data_config.OUT_DIR / "agent_ai_cache.json"    # saved AI answers, so a demo still works offline
NORMAL = ["normal1", "normal2"]
RUNS = {"abnormal": "Failure-injection run", "normal2": "Normal run 2", "normal1": "Normal run 1"}

# VM checks
Z_SLOW = 6.0              # reported spawn time this many robust sd above normal = slow
Z_EXTREME = 15.0          # high enough to raise an incident on its own
BOOT_MARGIN_S = 1.0       # live alarm: "VM Started" later than the slowest normal VM + this
IF_QUANTILE, IF_TREES, SEED = 0.01, 300, 0
VM_FEATURES = ["spawn_s", "build_s", "duration", "max_gap", "vm_lines", "vm_warnings"]

# system checks
QUIET_FRACTION = 0.05     # API requests below 5% of the normal rate ...
QUIET_MINUTES = 10        # ... for this many minutes in a row
SLOW_API_Z = 10.0

# AI explanation (Groq's OpenAI-compatible endpoint). Override with GROQ_MODEL in .env
GROQ_BASE = "https://api.groq.com/openai/v1"
GROQ_MODEL = "openai/gpt-oss-120b"
AI_TIMEOUT_S = 25
AI_TRIES = 3              # try this many different keys before falling back to rule text
