"""API for the live page: /api/live/..."""
import json
import queue
import threading
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.live import detector as D
from backend.live.engine import ENGINE

from . import analysis, memory, runbook, service

router = APIRouter(prefix="/api/live")


@router.on_event("startup")
def _start():
    service.start()


def everything():
    return {**ENGINE.snapshot(), "chats": [service.summary(c) for c in service.CHATS.values()]}


@router.get("/events")
def events():
    """Server-sent events: the replay, incidents and agents, as they happen."""
    service.start()
    q = ENGINE.subscribe()

    def stream():
        try:
            yield f"data: {json.dumps(everything(), default=str)}\n\n"
            while True:
                try:
                    yield f"data: {json.dumps(q.get(timeout=10), default=str)}\n\n"
                except queue.Empty:
                    yield ": still here\n\n"
        finally:
            if q in ENGINE.subscribers:
                ENGINE.subscribers.remove(q)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class Control(BaseModel):
    action: str
    value: Optional[float] = None


@router.post("/control")
def control(c: Control):
    service.start()
    if c.action == "start":
        ENGINE.start()
    elif c.action == "pause":
        ENGINE.pause()
    elif c.action == "reset":
        service.reset()
        ENGINE.reset()
    elif c.action == "speed":
        ENGINE.speed = max(1, min(int(c.value or 30), 300))
    elif c.action == "pause_on_alert":
        ENGINE.pause_on_alert = bool(c.value)
    elif c.action == "skip":
        threading.Thread(target=ENGINE.skip_to_next, daemon=True).start()
    else:
        raise HTTPException(400, "unknown action")
    return everything()


class NewChat(BaseModel):
    title: str = Field("New chat", max_length=80)
    incident_id: Optional[str] = None


@router.post("/chats")
def new_chat(b: NewChat):
    return service.public(service.new_chat(b.title, "you", b.incident_id))


def chat_or_404(cid):
    if cid not in service.CHATS:
        raise HTTPException(404, "no such chat")
    return service.CHATS[cid]


@router.get("/chats/{cid}")
def get_chat(cid: str):
    return service.public(chat_or_404(cid))


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=600)


@router.post("/chats/{cid}/messages")
def message(cid: str, m: Message):
    chat_or_404(cid)
    if ENGINE.det is None:
        raise HTTPException(409, "Start the log replay first, so there is something to look at.")
    return {"turn": service.ask(cid, m.text.strip())}


@router.post("/incidents/{iid}/investigate")
def investigate(iid: str):
    if not ENGINE.incident(iid):
        raise HTTPException(404, "no such incident")
    return service.public(service.investigate(iid))


@router.get("/incidents/{iid}/graph")
def graph(iid: str):
    with ENGINE.lock:
        g = analysis.evidence_graph(ENGINE.clock, iid) if ENGINE.incident(iid) else None
    if not g:
        raise HTTPException(404, "no such incident")
    return g


class Decision(BaseModel):
    action: str = Field(max_length=300)
    action_id: str
    problem: str
    decision: str = Field(pattern="^(accepted|rejected)$")


@router.post("/incidents/{iid}/decisions")
def decide(iid: str, d: Decision):
    if not ENGINE.incident(iid):
        raise HTTPException(404, "no such incident")
    if d.action_id not in {a["id"] for a in runbook.load()} or d.problem not in D.TITLES:
        raise HTTPException(400, "unknown action")
    service.decide(iid, d.action, d.decision, d.action_id, d.problem)
    return {"ok": True}


@router.post("/decisions/forget")
def forget():
    memory.forget()
    for i in ENGINE.incidents:
        i["decisions"] = []
        ENGINE.publish({"type": "incident", "incident": ENGINE.public(i), "what": "decision"})
    return {"ok": True}


@router.get("/eval")
def evaluation():
    from backend import config
    p = config.DATA_DIR / "processed" / "team_eval.json"
    if not p.exists():
        raise HTTPException(404, "Run: python -m backend.agents.team.evals")
    return json.loads(p.read_text(encoding="utf-8"))
