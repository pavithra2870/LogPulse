"""Quick checks for saved decisions, runbooks, the link check and address hiding. No chat AI is called.

    python -m backend.agents.team.checks
"""
import tempfile
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from backend.agents import mask
from backend.live.engine import ENGINE, cleanup_risk

from . import analysis as A
from . import llm, memory, runbook, verify

DONE = []


def check(name, ok):
    DONE.append(bool(ok))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}", flush=True)


def addresses():
    text = "Server 10.251.107.50 and /10.250.19.102:50010 failed."
    hidden = mask.hide(text)
    check("addresses are hidden", not mask.IP.search(hidden))
    check("and come back unchanged", mask.show(hidden) == text)
    check("an address the model made up is rejected", verify.problems("Check srv-999 now.", text))
    check("'failed because the mass cleanup ...' is rejected, an honest 'because' is not", verify.certain_cause("Deletes failed because the mass cleanup removed them.")
          and not verify.certain_cause("Risk is low because all pieces were being deleted anyway."))

    sent = []

    class Fake:
        def __init__(self, **kw):
            pass

        def bind_tools(self, tools):
            return self

        def invoke(self, messages):
            sent.extend(messages)
            alias = mask.hide("10.251.107.50")
            return AIMessage(f"Look at {alias}.", tool_calls=[{"name": "search_logs", "args": {"text": alias}, "id": "1", "type": "tool_call"}])

    real, keys, off = llm.ChatGroq, llm.api_keys, llm.OFF
    llm.ChatGroq, llm.api_keys, llm.OFF = Fake, lambda: ["fake"], False
    try:
        call = AIMessage("", tool_calls=[{"name": "search_logs", "args": {"text": "10.251.107.50"}, "id": "0", "type": "tool_call"}])
        r = llm.ask([HumanMessage(text), call, ToolMessage('{"server": "10.251.107.50"}', tool_call_id="0")])
    finally:
        llm.ChatGroq, llm.api_keys, llm.OFF = real, keys, off
    leaked = [m for m in sent if mask.IP.search(str(m.content) + str(getattr(m, "tool_calls", "")) + str(m.additional_kwargs))]
    check("nothing sent to the model holds an address (text, tool calls, tool results)", sent and not leaked)
    check("the model's reply and tool choice get the real address back", "10.251.107.50" in r.content and r.tool_calls[0]["args"]["text"] == "10.251.107.50")


def books():
    acts = runbook.load()
    check(f"runbooks load: {len(acts)} actions with unique ids", len(acts) == 11 and len({a["id"] for a in acts}) == len(acts))
    nothing = {"kind": "copy_failed", "kinds": {"copy_failed"}, "n": 20, "cleanup": False, "folder": None, "servers": [], "factors": [], "deleted": 0, "short": 0, "risky": []}
    check("no runbook is forced onto a problem it does not cover", runbook.match(nothing) == [])


def decisions(now):
    first = A.rank_actions(now, "INC-2")
    top = first["card"]["actions"][0]
    check("each action shows its runbook, impact and risk", all(a["source"] and a["impact"] and a["risk"] for a in first["card"]["actions"]))
    memory.record("INC-2", "x", "delete_error", top["id"], top["action"], "rejected")
    check("the decision is written to disk", memory.PATH.exists() and top["id"] in memory.PATH.read_text(encoding="utf-8"))
    again = A.rank_actions(now, "INC-2")
    last = again["card"]["actions"][-1]
    check("a rejected action is held back and listed last", last["id"] == top["id"] and last["held_back"] and again["card"]["actions"][0]["id"] != top["id"])
    check("the agent no longer puts it first", top["action"][1:] not in again["say"] and "rejected before" in again["say"])
    memory.record("INC-2", "x", "delete_error", top["id"], top["action"], "accepted")
    check("changing your mind brings it back", A.rank_actions(now, "INC-2")["card"]["actions"][0]["id"] == top["id"])
    check("'has this happened before' now includes the decision", A.find_similar_past(now, "INC-2")["data"].get("what_people_decided"))
    memory.record("INC-2", "x", "delete_error", top["id"], top["action"], "rejected")
    memory.forget()
    check("'forget decisions' restores the original ranking", A.rank_actions(now, "INC-2")["say"] == first["say"])


def links(now):
    got = A.link_events(now, "INC-2")["data"]["links"]
    cleanup = next((x for x in got if x["event"].startswith("Mass cleanup")), None)
    check("the cleanup link passes the check: it came first and is far above chance", cleanup and cleanup["check"] == "kept" and cleanup["times_more"] >= 2)
    later = [x for i in ENGINE.incidents for x in A.link_events(min(i["last"], ENGINE.clock), i["id"])["data"].get("links", []) if x["order"] == "after"]
    check("nothing that came later is ever kept", all(x["check"] != "kept" for x in later))


def levels(now):
    check("every incident is scored high, medium or low", all(i["severity"] in ("high", "medium", "low") for i in ENGINE.incidents))
    check("an early warning is scored from what followed earlier cleanups", cleanup_risk() == "high")
    f = A.forecast(now, "INC-2")["data"]
    check("every forecast carries a High, Medium or Low risk", f.get("risk") in ("High", "Medium", "Low"))
    early = A.forecast(ENGINE.incident("INC-2")["opened"] + 80, "INC-2")
    check("a forecast never says 'expect 0 to 0'", "0 to 0" not in early["say"] and early["data"].get("next_5_min_range") != [0, 0])
    d = A.describe_incident(now, "INC-2")["data"]
    check("an incident says which service reported it and how many servers are involved", "disk storage" in d["reported_by"][0] and d["servers_holding_these_pieces"] > 0)
    check("actions come with an expected recovery time", A.rank_actions(now, "INC-2")["card"].get("lasts", "").startswith("about"))


def main():
    memory.PATH = Path(tempfile.mkdtemp()) / "decisions.jsonl"      # never touch the real saved decisions
    print("Replaying the first hour ...", flush=True)
    ENGINE.run_until("2008-11-11 08:01:00")
    now = ENGINE.clock
    addresses()
    books()
    decisions(now)
    links(now)
    levels(now)
    print(f"{sum(DONE)} of {len(DONE)} checks passed")
    raise SystemExit(0 if all(DONE) else 1)


if __name__ == "__main__":
    main()
