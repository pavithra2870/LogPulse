"""The four specialists. Each is its own small LangGraph:   think -> tools -> think -> ... -> done

  think   the chat model picks tools (or finishes with a short finding)
  tools   LangGraph's ToolNode runs them

Guards, in code:  a specialist must use at least one tool  |  at most MAX_ROUNDS rounds
                  if the chat model is unavailable, it runs its default tools and reports their own sentences
"""
import json
import uuid
from functools import lru_cache
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode

from . import bus, llm, tools as t, verify

MAX_ROUNDS = 3
STYLE = (" Use your tools; never answer from memory. Call the tools you need together. Then reply in 1 or 2 short, plain sentences for a tired engineer:"
         " lead with the finding, copy numbers exactly, no bullet points, no greetings. A 'file piece' is an HDFS block. If tools find nothing, say so. Do not add expectations or causes the tools did not state. Never say something did not happen unless a tool says so; say you could not see it.")

SPECIALISTS = {
    "log_analysis": {
        "title": "Log analysis", "tools": [t.detect_anomalies, t.describe_incident, t.list_incidents, t.search_logs, t.inspect_piece],
        "default": lambda inc: ["describe_incident", "detect_anomalies"] if inc else ["detect_anomalies", "list_incidents"],
        "prompt": "You are the log analyst for an HDFS storage cluster. You find out WHAT happened and whether it is normal or an anomaly."},
    "correlation": {
        "title": "Correlation", "tools": [t.link_events, t.find_common_factors, t.build_timeline, t.find_similar_past],
        "default": lambda inc: ["link_events", "find_common_factors", "build_timeline", "find_similar_past"],
        "prompt": "You are the correlation analyst for an HDFS storage cluster. You find what is CONNECTED: linked events, shared servers or folders, and the order of events."
                  " Say 'linked' or 'likely', never 'caused'. A link whose check is not 'kept' was rejected: do not call it linked. For an incident use link_events, find_common_factors and build_timeline."},
    "prediction": {
        "title": "Prediction", "tools": [t.predict_new_pieces, t.forecast, t.rank_server_risk],
        "default": lambda inc: ["forecast", "predict_new_pieces", "rank_server_risk"],
        "prompt": "You are the prediction analyst for an HDFS storage cluster. You say what is likely NEXT: which new pieces may fail, whether it is getting worse, which servers are at risk."},
    "recommendation": {
        "title": "Recommendation", "tools": [t.rank_actions, t.estimate_impact],
        "default": lambda inc: ["estimate_impact", "rank_actions"],
        "prompt": "You are the recommendation analyst for an HDFS storage cluster. You say how bad it is and what to DO, only from the runbook tool. If nothing is needed, say that. Never suggest an action marked rejected_before."
                  " Use estimate_impact and rank_actions together."},
}


class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    rounds: int


def _calls(names):
    return [{"name": n, "args": {}, "id": uuid.uuid4().hex[:12], "type": "tool_call"} for n in names]


@lru_cache(maxsize=None)
def build(name):
    spec = SPECIALISTS[name]
    allowed = {x.name for x in spec["tools"]}

    def think(state, config):
        done = [m for m in state["messages"] if isinstance(m, ToolMessage)]
        default = spec["default"](config["configurable"].get("incident_id"))
        last = state["rounds"] >= MAX_ROUNDS
        try:
            r = llm.ask([SystemMessage(spec["prompt"] + STYLE)] + state["messages"], None if last else spec["tools"], max_tokens=350)
            r.tool_calls = [c for c in r.tool_calls if c["name"] in allowed]
            used = {(m.name) for m in done}
            r.tool_calls = [c for c in r.tool_calls if c["name"] not in used or c["args"]]      # no pointless repeats
            r.additional_kwargs = {}
            r.invalid_tool_calls = []
        except llm.Unavailable:
            r = AIMessage("")
        if not done and not r.tool_calls:           # must look at the data first
            r = AIMessage("", tool_calls=_calls(default))
        elif not done and name == "log_analysis" and config["configurable"].get("incident_id") and all(c["name"] != "describe_incident" for c in r.tool_calls):
            r = AIMessage(r.content, tool_calls=r.tool_calls + _calls(["describe_incident"]))      # an incident question always reads the incident
        return {"messages": [r], "rounds": state["rounds"] + 1}

    def next_step(state):
        return "tools" if state["messages"][-1].tool_calls else END

    g = StateGraph(AgentState)
    g.add_node("think", think)
    g.add_node("tools", ToolNode(spec["tools"], handle_tool_errors=lambda e: json.dumps({"error": type(e).__name__})))
    g.add_edge(START, "think")
    g.add_conditional_edges("think", next_step, ["tools", END])
    g.add_edge("tools", "think")
    return g.compile()


def run(name, task, c):
    """Run one specialist. c = the run's configurable values. Returns its finding."""
    c = {**c, "agent": name}
    bus.send(c, {"type": "agent", "agent": name, "status": "working", "task": task})
    inc = c.get("incident_id")
    ask = f"{task}\n(Log time now: {c['as_of_text'][11:16]}." + (f" Incident: {inc}.)" if inc else " No specific incident.)")
    config = {"configurable": {k: v for k, v in c.items()}, "recursion_limit": 12}
    try:
        state = build(name).invoke({"messages": [HumanMessage(ask)], "rounds": 0}, config)
        msgs = state["messages"]
    except Exception as e:      # an agent must never take the team down
        print(f"  {name} failed: {type(e).__name__}: {e}")
        msgs = []
    arts = [m.artifact for m in msgs if isinstance(m, ToolMessage) and m.artifact]
    said = msgs[-1].content.strip() if msgs and isinstance(msgs[-1], AIMessage) and isinstance(msgs[-1].content, str) else ""
    evidence = [a["data"] for a in arts] + [a["say"] for a in arts] + [ask]
    wrong = verify.problems(said, evidence) if said else []
    by_ai = bool(said) and not wrong
    text = said if by_ai else " ".join(a["say"] for a in arts[:2]) or "I could not check this."
    f = {"agent": name, "title": SPECIALISTS[name]["title"], "task": task, "text": text, "by_ai": by_ai, "rejected": wrong,
         "tools": [a["tool"] for a in arts], "cards": [a["card"] for a in arts], "facts": [{"tool": a["tool"], "say": a["say"], **a["data"]} for a in arts]}
    bus.send(c, {"type": "agent", "agent": name, "status": "done", **{k: f[k] for k in ("task", "text", "by_ai", "tools", "cards")}})
    return f
