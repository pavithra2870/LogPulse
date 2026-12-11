"""LogPulse API - serves the pipeline results to the dashboard.

Run:  venv\\Scripts\\uvicorn backend.api.main:app --reload --port 8000
Docs: http://localhost:8000/docs
"""
import json
from functools import lru_cache

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from backend.agents.log_analysis.api import router as agent_router
from backend.agents.team.api import router as team_router
from backend.data import config

app = FastAPI(title="LogPulse API", version="1.0", description="OpenStack and HDFS log analysis results")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"], allow_headers=["*"])
app.include_router(agent_router)
app.include_router(team_router)

SECTIONS = ["overview", "insights", "quality", "services", "templates", "timeline", "latency",
            "incidents", "lifecycle", "sessions", "anomalies", "evaluation"]


@lru_cache(maxsize=None)
def section(name):
    path = config.DASH_DIR / f"{name}.json"
    if not path.exists():
        raise HTTPException(503, f"{name}.json missing - run: python -m backend.data.run_pipeline")
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def logs():
    cols = ["timestamp", "source", "service", "component", "level", "instance_id", "request_id",
            "template_id", "message", "http_status", "resp_time", "line_no"]
    return pd.read_parquet(config.OUT_DIR / "logs.parquet", columns=cols)


def to_records(df):
    df = df.astype({"timestamp": str})
    return json.loads(df.to_json(orient="records"))


@app.get("/api/health")
def health():
    ready = all((config.DASH_DIR / f"{s}.json").exists() for s in SECTIONS)
    return {"status": "ok" if ready else "pipeline-not-run", "sections": SECTIONS}


@app.get("/api/section/{name}")
def get_section(name: str):
    if name not in SECTIONS:
        raise HTTPException(404, f"unknown section '{name}'")
    return section(name)


@app.get("/api/vm/{instance_id}")
def vm(instance_id: str):
    rows = [r for r in section("sessions")["rows"] if r["instance_id"] == instance_id]
    if not rows:
        raise HTTPException(404, "VM not found")
    lines = logs()[logs()["instance_id"] == instance_id].sort_values("timestamp")
    return {"session": rows[0], "lines": to_records(lines)}


@app.get("/api/logs")
def search_logs(
    source: str | None = None, level: str | None = None, service: str | None = None,
    template_id: str | None = None, q: str | None = None,
    start: str | None = None, end: str | None = None,
    limit: int = Query(200, le=2000), offset: int = 0,
):
    d = logs()
    if source: d = d[d["source"] == source]
    if level: d = d[d["level"].isin(level.split(","))]
    if service: d = d[d["service"] == service]
    if template_id: d = d[d["template_id"] == template_id]
    if start: d = d[d["timestamp"] >= pd.Timestamp(start)]
    if end: d = d[d["timestamp"] < pd.Timestamp(end)]
    if q: d = d[d["message"].str.contains(q, case=False, regex=False, na=False)]
    return {"total": int(len(d)), "offset": offset, "rows": to_records(d.iloc[offset:offset + limit])}


# ---------------------------------------------------------------- model experiments (backend/models)
LAB = ["models", "lstm", "transformer", "context", "cleanup", "forecast", "changepoint"]


@app.get("/api/models")
def model_lab():
    folder = config.ROOT / "data" / "processed" / "hdfs" / "agent"
    found = {n: json.loads((folder / f"{n}.json").read_text(encoding="utf-8")) for n in LAB if (folder / f"{n}.json").exists()}
    if "models" not in found:
        raise HTTPException(404, "Run: python -m backend.agents.log_analysis.hdfs_prepare")
    return found


# ---------------------------------------------------------------- HDFS dataset
HDFS_OUT = config.ROOT / "data" / "processed" / "hdfs"
HDFS_SECTIONS = ["overview", "timeline", "events", "failures", "nodes", "quality", "insights", "clusters"]


@app.get("/api/hdfs/section/{name}")
def hdfs_section(name: str):
    if name not in HDFS_SECTIONS:
        raise HTTPException(404, f"unknown section '{name}'")
    path = HDFS_OUT / "dashboard" / f"{name}.json"
    if not path.exists():
        raise HTTPException(503, f"{name}.json missing - run: python -m backend.data.hdfs_pipeline")
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def hdfs_lines():
    return pd.read_parquet(HDFS_OUT / "lines_explorer.parquet")


@app.get("/api/hdfs/logs")
def hdfs_logs(level: str | None = None, event: str | None = None, block: str | None = None, q: str | None = None,
              failed: bool | None = None, limit: int = Query(200, le=2000), offset: int = 0):
    d = hdfs_lines()
    if level: d = d[d["level"] == level]
    if event: d = d[d["event"] == event]
    if block: d = d[d["block"] == block]
    if failed is not None: d = d[d["failed"] == failed]
    if q: d = d[d["message"].str.contains(q, case=False, regex=False, na=False)]
    return {"total": int(len(d)), "offset": offset, "rows": to_records(d.iloc[offset:offset + limit])}
