"""What people decided about recommended actions. One line per decision, only ever added to, kept across restarts."""
import json
import threading
import time

from backend import config

PATH = config.DATA_DIR / "processed" / "decisions.jsonl"
_lock = threading.Lock()


def _add(row):
    with _lock:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"saved": time.strftime("%Y-%m-%d %H:%M:%S"), **row}) + "\n")


def record(incident, opened, problem, action_id, action, decision):
    _add({"incident": incident, "opened": opened, "problem": problem, "action_id": action_id, "action": action, "decision": decision})


def forget():
    """Start fresh. Old lines stay in the file; they are just no longer used."""
    _add({"decision": "forget"})


def rows():
    """Decisions that still count: after the last 'forget', and only the newest per incident and action."""
    if not PATH.exists():
        return []
    latest = {}
    for line in PATH.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("decision") == "forget":
            latest.clear()
            continue
        key = (r.get("incident"), r.get("opened"), r.get("action_id"))
        latest.pop(key, None)
        latest[key] = r
    return list(latest.values())


def past(problem, action_id):
    """The newest decision on this action for this kind of problem, with counts. None if never decided."""
    hits = [r for r in rows() if r["problem"] == problem and r["action_id"] == action_id]
    if not hits:
        return None
    return {"last": hits[-1]["decision"], "incident": hits[-1]["incident"], "accepted": sum(r["decision"] == "accepted" for r in hits), "rejected": sum(r["decision"] == "rejected" for r in hits)}
