"""API for Agent 1. /api/agent/stream sends each graph step live (server-sent events), then the result."""
import json

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from . import config, graph

router = APIRouter(prefix="/api/agent")
LAST = {}      # last result per run, so a page refresh does not lose it


@router.get("/stream")
def stream(run: str = "abnormal", ai: bool = True, dataset: str = "openstack"):
    if dataset not in ("openstack", "hdfs") or (dataset == "openstack" and run not in config.RUNS):
        raise HTTPException(404, f"unknown dataset or run '{dataset}/{run}'")

    def events():
        try:
            for kind, data in graph.stream(run, ai, dataset):
                if kind == "result":
                    LAST[(dataset, data["run"])] = data
                yield f"event: {kind}\ndata: {json.dumps(data, default=str)}\n\n"
        except Exception as e:
            yield f"event: failed\ndata: {json.dumps({'message': f'{type(e).__name__}: {e}'})}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@router.get("/eval")
def evaluation():
    """Scores from the last run of the evaluation script."""
    path = config.ROOT / "data" / "processed" / "agent_eval.json"
    if not path.exists():
        raise HTTPException(404, "Run: python -m backend.agents.log_analysis.eval_agent")
    return json.loads(path.read_text(encoding="utf-8"))


@router.get("/result")
def result(run: str = "abnormal", dataset: str = "openstack"):
    """The latest findings for a run: this is what the next agents read."""
    key = (dataset, "test" if dataset == "hdfs" else run)
    if key not in LAST:
        raise HTTPException(404, "not run yet")
    return LAST[key]
