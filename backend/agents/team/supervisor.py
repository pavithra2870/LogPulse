"""The supervisor: one LangGraph that manages the four specialists.

        START -> supervisor -> (one or more specialists, in parallel) -> supervisor -> ... -> answer -> END

It can be started by an alert (incident / warning / update) or by a person's question.
  * alert:     code fixes the first rounds, so nothing important is skipped; then the AI may ask one follow-up
  * question:  the AI chooses which specialists to hand the question to
Chat memory is kept per chat by LangGraph's checkpointer.
"""
import json
import operator
import re
from functools import lru_cache
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Send

from . import bus, llm, specialists, verify

NAMES = list(specialists.SPECIALISTS)
MAX_ROUNDS = 3


# ------------------------------------------------------------ handing over work is itself a tool
@tool
def delegate(specialists: list[Literal["log_analysis", "correlation", "prediction", "recommendation"]], task: str):
    """Hand the question to one or more specialists; list every one the question needs.
    log_analysis = facts: what happened, counts, status, is it normal, search logs.
    correlation = explanation: why, story, timeline, links, what things share, has it happened before, folders, cleanups.
    prediction = future: trend, will it get worse, which servers or data are at risk.
    recommendation = judgement: what to do, how bad, worry, ignore, escalate, is data safe."""


@tool
def reply_directly(text: str):
    """Only for greetings, thanks, who you are, or a topic unrelated to this storage cluster."""


ROUTER = ("You are the supervisor of four specialists watching an HDFS storage cluster's logs. Always call exactly one tool: delegate or reply_directly."
          " In delegate, list one specialist for each thing the person wants: a question with two parts needs two specialists, three parts needs three."
          " Any question about a situation, a worry or a decision is about this cluster, even if short or casual: delegate it."
          " Write the task as one clear sentence, resolving words like 'it' from the chat."
          " For unrelated topics use reply_directly and say you only cover this storage cluster.")
REVIEW = ("You are the supervisor. Read the question and what your specialists found. If the findings already answer the question, reply only: OK."
          " If something the question asks for is missing, call delegate with the one other specialist who can get it. Do not ask for more than the question needs.")
WRITER = ("You are LogPulse, the advisor for an HDFS storage cluster. Write the final answer from the specialists' findings only."
          " At most 3 short sentences in plain English: answer the question first, then the most useful next fact."
          " Copy numbers, times, servers and folders exactly; never calculate. A 'file piece' is an HDFS block."
          " Say events are 'linked' or 'likely', never that one 'caused' another. Never suggest an action marked rejected_before. No greetings, no bullet points, no headings. If the findings do not cover something, say you could not see it; never claim it did not happen.")
KEYWORDS = {
    "recommendation": r"\b(to do|i do|we do|fix|action|recommend|should|solve|urgent|danger|serious|bad|impact|safe)\b",
    "correlation": r"\b(why|connect\w*|relat\w*|link\w*|cause\w*|share|common|before|first|timeline|together|similar|pattern|seen|folder\w*)\b",
    "prediction": r"\b(next|predict\w*|future|will|worse|risk\w*|likely|forecast|soon)\b",
    "log_analysis": r"\b(what|wrong|happen\w*|error\w*|log\w*|show|find|search|incident\w*|anomal\w*|normal|problem\w*|blk_\S+|status|how many)\b",
}
UNSURE = re.compile(r"could(n't| not)|can('t|not)|do(es)?(n't| not) (show|say|specify|include|identify|contain)|no (information|data|details)|not (available|shown|specified|identified)", re.I)
EVERYTHING = re.compile(r"\b(everything|full investigation|investigate (it )?(all|fully)|all (four )?agents)\b", re.I)
SMALL_TALK = re.compile(r"^\s*(hi|hello|hey|thanks?|thank you|ok(ay)?|cool|great|bye|who are you\??|what can you do\??)[\s!.]*$", re.I)


# Words that mean the question is about this cluster. The supervisor may not answer such a question by itself.
ABOUT = re.compile(r"delet|error|\blogs?\b|server|folder|block|blk_|piece|cop(y|ied|ies)|incident|inc-\d|cleanup|anomal|fail|\bdata\b|grep|search|wrong|broke|weird|problem|happen|pattern|\bseen\b|urgent|wake|ignore|\bfix", re.I)


def add(old, new):
    return [] if new is None else (old or []) + new


class TeamState(TypedDict):
    messages: Annotated[list, add_messages]      # the chat: people and LogPulse
    question: str
    trigger: str                                 # user | incident | warning | update
    findings: Annotated[list, add]               # what specialists reported this turn (None resets)
    plan: list                                   # who to send work to now
    rounds: int
    reply: str                                   # set when the supervisor answers directly
    route: str                                   # how the last routing decision was made: ai | code


TASKS = {
    "incident": [[("log_analysis", "Say what happened in this incident and whether it is normal."), ("correlation", "Find what this incident is linked to, what affected pieces share, and the order of events."),
                  ("prediction", "Say what is likely to happen next in this incident.")], [("recommendation", "Say how serious this incident is and what to do first.")]],
    "warning": [[("prediction", "A mass cleanup just started. Use only the forecast tool, and say what is likely to happen next."), ("recommendation", "Say what to do about this warning.")]],
    "update": [[("log_analysis", "This incident has grown. Say what has changed."), ("recommendation", "Say how serious it is now and what to do first.")]],
}


def by_keywords(q):
    low = q.lower()
    hit = [n for n, rx in KEYWORDS.items() if re.search(rx, low)]
    special = [n for n in hit if n != "log_analysis"]
    return special[:2] or hit or ["log_analysis"]


def supervisor(state, config):
    c = config["configurable"]
    rounds, done = state.get("rounds", 0), state.get("findings") or []
    trigger = state["trigger"]
    out = {"plan": [], "rounds": rounds + 1, "reply": "", "route": state.get("route") or "code"}
    if trigger != "user":
        fixed = TASKS[trigger]
        if rounds < len(fixed):
            out["plan"] = [{"agent": a, "task": t} for a, t in fixed[rounds]]
        return out
    if rounds >= MAX_ROUNDS:
        return out
    q = state["question"]
    if done:        # specialists have reported: is anything still missing?
        asked = {f["agent"] for f in done}
        if rounds >= 2 or len(asked) >= 3 or not any(UNSURE.search(f["text"]) for f in done):
            return out
        try:            # the supervisor checks the work and may send for one more specialist
            found = "\n".join(f"{f['agent']}: {f['text']}" for f in done)
            r = llm.ask([SystemMessage(REVIEW), HumanMessage(f"Question: {q}\nFindings:\n{found}")], [delegate], max_tokens=150)
            for call in r.tool_calls[:1]:
                n = next((x for x in call["args"].get("specialists", []) if x in NAMES and x not in asked), None)
                if n:
                    out["plan"] = [{"agent": n, "task": str(call["args"].get("task") or q)}]
                    bus.send(c, {"type": "agent", "agent": "supervisor", "status": "done", "text": f"Also asked {specialists.SPECIALISTS[n]['title']}"})
        except llm.Unavailable:
            pass
        return out
    if EVERYTHING.search(q):
        out["plan"] = [{"agent": n, "task": q} for n in NAMES]
        return out
    bus.send(c, {"type": "agent", "agent": "supervisor", "status": "working", "task": "Choosing who should answer"})
    history = [m for m in state["messages"][-7:-1]]
    try:
        r = llm.ask([SystemMessage(ROUTER + f" Log time now: {c['as_of_text'][11:16]}." + (f" This chat is about {c['incident_id']}." if c.get("incident_id") else ""))]
                    + history + [HumanMessage(q)], [delegate, reply_directly], max_tokens=400)
        plan, said = [], str(r.content)
        for call in r.tool_calls:
            if call["name"] == "reply_directly":
                said = str(call["args"].get("text") or said)
            for n in call["args"].get("specialists", []) if call["name"] == "delegate" else []:
                if n in NAMES and n not in {x["agent"] for x in plan}:
                    plan.append({"agent": n, "task": str(call["args"].get("task") or q)})
        out["route"] = "ai"
        if plan:
            out["plan"] = plan
        elif SMALL_TALK.match(q) or not ABOUT.search(q):
            chose = any(x["name"] == "reply_directly" for x in r.tool_calls)
            out["reply"] = (said.strip() if chose else "") or "I watch this storage cluster's logs. Ask me what is wrong, why, what is next, or what to do."
        else:               # the AI tried to answer a cluster question by itself: hand it over anyway
            out.update(plan=[{"agent": n, "task": q} for n in by_keywords(q)], route="code")
    except llm.Unavailable:
        if SMALL_TALK.match(q):
            out["reply"] = "I watch this storage cluster's logs. Ask me what is wrong, why, what is next, or what to do."
        else:
            out["plan"] = [{"agent": n, "task": q} for n in by_keywords(q)]
    if out["plan"]:
        bus.send(c, {"type": "agent", "agent": "supervisor", "status": "done", "text": "Asked " + ", ".join(specialists.SPECIALISTS[p["agent"]]["title"] for p in out["plan"]), "route": out["route"]})
    return out


def hand_over(state):
    """Conditional edge: send work to the chosen specialists (in parallel), or go and answer."""
    return [Send(p["agent"], {"task": p["task"]}) for p in state["plan"]] or "answer"


def specialist_node(name):
    def node(state, config):
        return {"findings": [specialists.run(name, state["task"], dict(config["configurable"]))]}
    return node


def plain_answer(state):
    """Built from the specialists' own sentences, without AI."""
    order = {n: i for i, n in enumerate(NAMES)}
    return " ".join(f["facts"][0]["say"] if f["facts"] else f["text"] for f in sorted(state["findings"], key=lambda f: order[f["agent"]]))


def answer(state, config):
    c = config["configurable"]
    if state.get("reply"):
        return {"messages": [AIMessage(state["reply"])]}
    found = state["findings"]
    if not found:
        return {"messages": [AIMessage("I could not find out. Please try asking in another way.")]}
    bus.send(c, {"type": "agent", "agent": "supervisor", "status": "working", "task": "Writing the answer"})
    facts = [{"specialist": f["agent"], "finding": f["text"], "facts": f["facts"]} for f in found]
    text = json.dumps(facts, default=str)
    if len(text) > 7000:
        text = json.dumps([{"specialist": f["agent"], "finding": f["text"], "facts": [x["say"] for x in f["facts"]]} for f in found])
    past = [m for m in state["messages"][-5:-1]]
    evidence = text + json.dumps([m.content for m in past]) + state["question"] + c["as_of_text"]
    ask = f"{'Question' if state['trigger'] == 'user' else 'Tell the engineer about this'}: {state['question']}\nFINDINGS: {text}"
    reply, ok, note = "", False, ""
    for _ in range(2):
        try:
            reply = str(llm.ask([SystemMessage(WRITER)] + past + [HumanMessage(ask + note)], max_tokens=300).content).strip()
        except llm.Unavailable:
            break
        wrong = verify.problems(reply, evidence)
        if reply and not wrong and not verify.certain_cause(reply):
            ok = True
            break
        note = f"\nYour last draft was rejected. {'Not in the findings: ' + ', '.join(wrong) + '.' if wrong else 'Do not say one thing caused another.'} Write it again."
    if not ok:
        reply = plain_answer(state)
    bus.send(c, {"type": "agent", "agent": "supervisor", "status": "done", "text": "Answer written" if ok else "Answer built from the findings", "by_ai": ok})
    return {"messages": [AIMessage(reply, additional_kwargs={"by_ai": ok})]}


@lru_cache(maxsize=1)
def build():
    g = StateGraph(TeamState)
    g.add_node("supervisor", supervisor)
    g.add_node("answer", answer)
    for n in NAMES:
        g.add_node(n, specialist_node(n))
        g.add_edge(n, "supervisor")
    g.add_edge(START, "supervisor")
    g.add_conditional_edges("supervisor", hand_over, NAMES + ["answer"])
    g.add_edge("answer", END)
    return g.compile(checkpointer=InMemorySaver())


def run(chat, question, as_of, as_of_text, trigger="user", incident_id=None, turn=0):
    """One turn of a chat. Returns the final state."""
    config = {"configurable": {"thread_id": chat, "chat": chat, "turn": turn, "as_of": as_of, "as_of_text": as_of_text, "incident_id": incident_id}, "recursion_limit": 25}
    return build().invoke({"messages": [HumanMessage(question)], "question": question, "trigger": trigger, "findings": None, "plan": [], "rounds": 0, "reply": "", "route": ""}, config)
