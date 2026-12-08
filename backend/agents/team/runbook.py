"""The runbooks are documents in the runbooks folder, written by us. This file reads them.

Each action names a condition (when:). The conditions are below; they look only at evidence the tools measured.
ev is built in analysis.rank_actions.
"""
import re
from functools import lru_cache
from pathlib import Path

FOLDER = Path(__file__).parent / "runbooks"
FIELDS = ("when", "why", "impact", "risk", "helps", "sure", "effort")

WHEN = {
    "cleanup_just_started": lambda e: e["cleanup"] and not e["kind"],
    "mostly_being_deleted": lambda e: e["n"] and e["deleted"] >= 0.8 * e["n"],
    "delete_errors_with_cleanup": lambda e: e["kind"] == "delete_error" and e["cleanup"],
    "delete_errors_on_one_server": lambda e: e["kind"] == "delete_error" and e["servers"],
    "affected_were_recopied": lambda e: any("copied again" in f["factor"] for f in e["factors"]),
    "pieces_lack_copies": lambda e: e["short"] >= 1,
    "saving_errors": lambda e: e["kinds"] & {"write_error", "stalled_write"},
    "early_warning_model": lambda e: e["kind"] == "predicted_failure",
    "empty_packets": lambda e: e["kind"] == "empty_packet",
    "risky_server": lambda e: e["risky"] and e["kind"] != "delete_error",
    "unexpected_copies": lambda e: e["kind"] == "unexpected_copy",
}


@lru_cache(maxsize=1)
def load():
    actions = []
    for path in sorted(FOLDER.glob("*.md")):
        book, title = re.match(r"# (\S+): (.+)", path.read_text(encoding="utf-8")).groups()
        for block in re.split(r"^## ", path.read_text(encoding="utf-8"), flags=re.M)[1:]:
            aid, do = block.splitlines()[0].split(": ", 1)
            a = {"id": aid, "do": do.strip(), "runbook": book, "title": title.strip()}
            a.update({k: v.strip() for k, v in re.findall(r"^- (\w+): (.+)$", block, re.M)})
            missing = [k for k in FIELDS if k not in a]
            if missing or a["when"] not in WHEN:
                raise ValueError(f"{path.name} {aid}: " + (f"missing {missing}" if missing else f"unknown condition {a['when']}"))
            actions.append(a)
    return actions


def match(ev):
    """Every runbook action whose condition the evidence meets, with the blanks filled in."""
    server = ev["servers"][0] if ev["servers"] else None
    fill = {"folder": ev["folder"] or "that folder", "server": server, "risky": ev["risky"][0] if ev["risky"] else None, "n": ev["n"], "deleted": ev["deleted"], "short": ev["short"],
            "share": next((f["affected_percent"] for f in ev["factors"] if f["factor"] == f"Server {server}"), 0)}
    return [{**a, "do": a["do"].format(**fill), "why": a["why"].format(**fill)} for a in load() if WHEN[a["when"]](ev)]
