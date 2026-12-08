"""Chats and background work. Alerts start incident chats; people start their own. People go first in the queue.

Detection never waits for the AI: the engine only drops a job in a queue, and a worker thread picks it up.
"""
import itertools
import queue
import threading
import time
import traceback

from backend.live import detector as D
from backend.live.engine import ENGINE

from . import bus, memory, supervisor

CHATS = {}                       # id -> chat
_jobs, _n = queue.PriorityQueue(), itertools.count()
_lock = threading.RLock()
_chat_no = itertools.count(1)


def public(chat):
    return {k: chat[k] for k in ("id", "title", "by", "incident_id", "turns")}


def summary(chat):
    t = chat["turns"]
    return {"id": chat["id"], "title": chat["title"], "by": chat["by"], "incident_id": chat["incident_id"], "busy": bool(t and t[-1]["status"] == "working"), "turns": len(t)}


def new_chat(title="New chat", by="you", incident_id=None):
    cid = f"chat-{next(_chat_no)}-{int(time.time())}"
    chat = {"id": cid, "title": title, "by": by, "incident_id": incident_id, "turns": [], "gen": ENGINE._gen}
    with _lock:
        CHATS[cid] = chat
    bus.LISTENERS[cid] = lambda e: _progress(cid, e)
    ENGINE.publish({"type": "chat", "chat": summary(chat)})
    return chat


def _progress(cid, e):
    """An agent started, called a tool or finished: store it on the turn and tell the page."""
    chat = CHATS.get(cid)
    if not chat or e["turn"] is None or e["turn"] >= len(chat["turns"]):
        return
    turn = chat["turns"][e["turn"]]
    with _lock:
        a = next((x for x in turn["agents"] if x["agent"] == e["agent"]), None)
        if a is None:
            a = {"agent": e["agent"], "status": "working", "calls": []}
            turn["agents"].append(a)
        if e["type"] == "tool":
            a["calls"].append(e["tool"])
        else:
            a.update({k: v for k, v in e.items() if k not in ("type", "turn")})
    _tell(cid, e["turn"])


def _tell(cid, n):
    chat = CHATS[cid]
    ENGINE.publish({"type": "turn", "chat": cid, "n": n, "turn": chat["turns"][n], "summary": summary(chat)})


def _add(chat, question, trigger, priority, as_of):
    turn = {"question": question, "trigger": trigger, "as_of": D.text(as_of), "status": "working", "agents": [], "answer": None, "by_ai": None, "seconds": None}
    with _lock:
        chat["turns"].append(turn)
        n = len(chat["turns"]) - 1
    _tell(chat["id"], n)
    _jobs.put((priority, next(_n), chat["id"], n, as_of))
    return n


def ask(cid, text, incident_id=None):
    """A person's question. Answered as of the replay clock at this moment."""
    chat = CHATS[cid]
    if chat["title"] == "New chat":
        chat["title"] = text[:48]
    if incident_id:
        chat["incident_id"] = incident_id
    return _add(chat, text, "user", 0, ENGINE.clock)


def incident_chat(iid):
    return next((c for c in CHATS.values() if c["by"] == "logpulse" and c["incident_id"] == iid and c["gen"] == ENGINE._gen), None)


def on_incident(iid, what, now):
    """Called by the engine, in code: this is how an alert wakes the agents."""
    i = ENGINE.incident(iid)
    chat = incident_chat(iid)
    if chat is None:
        chat = new_chat(f"{iid}: {i['title']}", "logpulse", iid)
    chat["title"] = f"{iid}: {i['title']}"
    if what == "grew":
        if any(t["status"] == "working" for t in chat["turns"]):
            return                  # an investigation is already running
        _add(chat, f"Update on {iid}: {i['title']}", "update", 2, now)
    else:
        _add(chat, f"{iid}: {i['title']}", "warning" if what == "warning" else "incident", 1, now)


def investigate(iid):
    """A person asks for the full investigation of an incident."""
    i = ENGINE.incident(iid)
    chat = incident_chat(iid) or new_chat(f"{iid}: {i['title']}", "logpulse", iid)
    _add(chat, f"{iid}: {i['title']}", "incident", 0, ENGINE.clock)
    return chat


def decide(iid, action, decision, action_id, problem):
    i = ENGINE.incident(iid)
    memory.record(iid, D.text(i["opened"]), problem, action_id, action, decision)
    i["decisions"] = [d for d in i["decisions"] if d["action"] != action] + [{"action": action, "decision": decision, "time": D.text(ENGINE.clock)}]
    ENGINE.publish({"type": "incident", "incident": ENGINE.public(i), "what": "decision"})


def _worker(only_people):
    while True:
        job = _jobs.get()
        prio, _, cid, n, as_of = job
        if only_people and prio > 0:        # keep one worker free for people
            _jobs.put(job)
            time.sleep(0.3)
            continue
        chat = CHATS.get(cid)
        if not chat:
            continue
        turn, t0 = chat["turns"][n], time.time()
        try:
            s = supervisor.run(cid, turn["question"], as_of, D.text(as_of), turn["trigger"], chat["incident_id"], n)
            m = s["messages"][-1]
            turn.update(status="done", answer=m.content, by_ai=m.additional_kwargs.get("by_ai"), route=s["route"])
        except Exception:
            traceback.print_exc()
            turn.update(status="failed", answer="Something went wrong while investigating. Please ask again.")
        turn["seconds"] = round(time.time() - t0, 1)
        _tell(cid, n)


def reset():
    with _lock:
        CHATS.clear()
        bus.LISTENERS.clear()
    while not _jobs.empty():
        try:
            _jobs.get_nowait()
        except queue.Empty:
            break


_started = False


def start():
    global _started
    if not _started:
        _started = True
        ENGINE.on_incident = on_incident
        for only_people in (True, False):
            threading.Thread(target=_worker, args=(only_people,), daemon=True).start()
