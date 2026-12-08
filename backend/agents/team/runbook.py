"""The runbook: what to do, written by us. Each rule says WHEN it applies (from evidence), WHAT to do and WHY.

when(ev) returns None, or (how much it helps, how sure we are). ev is built in analysis.rank_actions.
"""


def first(xs):
    return xs[0] if xs else None


def share(e):
    """Share of affected pieces on the server that stands out most."""
    return next((f["affected_percent"] for f in e["factors"] if f["factor"] == f"Server {first(e['servers'])}"), 0)


RUNBOOK = [
    {"effort": "low", "when": lambda e: ("all", "high") if e["cleanup"] and not e["kind"] else None,
     "do": lambda e: f"Watch for delete errors in {e['folder']} over the next 15 minutes",
     "why": lambda e: "Most earlier mass cleanups were followed by them."},
    {"effort": "low", "when": lambda e: ("all", "high") if e["n"] and e["deleted"] >= 0.8 * e["n"] else None,
     "do": lambda e: "Do not restore these pieces; let the cleanup finish",
     "why": lambda e: f"{e['deleted']:,} of {e['n']:,} were being deleted anyway, so wanted data is not at risk."},
    {"effort": "medium", "when": lambda e: ("many", "high") if e["kind"] == "delete_error" and e["cleanup"] else None,
     "do": lambda e: "Delete big folders in smaller batches next time",
     "why": lambda e: f"The errors came with the mass cleanup of {e['folder']}."},
    {"effort": "medium", "when": lambda e: ("many", "medium") if e["kind"] == "delete_error" and e["servers"] else None,
     "do": lambda e: f"Compare the block list on server {first(e['servers'])} with the manager's list",
     "why": lambda e: f"It held {share(e)}% of the affected pieces, far more than for healthy ones."},
    {"effort": "low", "when": lambda e: ("some", "medium") if any("copied again" in f["factor"] for f in e["factors"]) else None,
     "do": lambda e: "Check that re-copied pieces are removed cleanly from their old servers",
     "why": lambda e: "Affected pieces had been copied again far more often than healthy ones."},
    {"effort": "low", "when": lambda e: ("all", "high") if e["short"] >= 1 else None,
     "do": lambda e: f"Make new copies of the {e['short']} pieces that lack 3 copies",
     "why": lambda e: "Until they have 3 copies, that data can be lost."},
    {"effort": "medium", "when": lambda e: ("many", "medium") if e["kinds"] & {"write_error", "stalled_write"} else None,
     "do": lambda e: "Check the network between the storage servers",
     "why": lambda e: "Saving errors here are mostly broken streams between servers."},
    {"effort": "medium", "when": lambda e: ("many", "medium") if e["kind"] == "predicted_failure" else None,
     "do": lambda e: f"Check the job that is writing to {e['folder']}",
     "why": lambda e: "Its new pieces look unhealthy within their first minute."},
    {"effort": "medium", "when": lambda e: ("many", "medium") if e["kind"] == "empty_packet" else None,
     "do": lambda e: "Check the program that is writing the data",
     "why": lambda e: "Servers received empty data, which points to the sender."},
    {"effort": "high", "when": lambda e: ("some", "medium") if e["risky"] and e["kind"] != "delete_error" else None,
     "do": lambda e: f"Stop sending new pieces to server {first(e['risky'])} until it is checked",
     "why": lambda e: "It is clearly riskier than the average server."},
    {"effort": "medium", "when": lambda e: ("some", "medium") if e["kind"] == "unexpected_copy" else None,
     "do": lambda e: "Look for late reports from storage servers",
     "why": lambda e: "Servers reported copies the manager did not expect."},
]
