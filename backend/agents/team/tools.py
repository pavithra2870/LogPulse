"""LangChain tools the agents can call. Each one wraps a function in analysis.py.

The AI chooses a tool and its arguments. It can NOT choose the time: as_of comes from the run's config, so no
tool can look past the replay clock. A tool returns text for the AI and an artifact (the card people see).
"""
import json
from typing import Optional

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from . import analysis as A
from . import bus


def _run(name, config, incident_id=None, pass_incident=True, **kw):
    c = config["configurable"]
    bus.tool(c, name)
    if pass_incident:
        kw["incident_id"] = incident_id or c.get("incident_id")
    r = getattr(A, name)(c["as_of"], **kw)
    return json.dumps({"finding": r["say"], **r["data"]}, default=str), {"tool": name, "say": r["say"], "data": r["data"], "card": r["card"]}


# ------------------------------------------------------------ log analysis
@tool(response_format="content_and_artifact")
def detect_anomalies(config: RunnableConfig, minutes: int = 5):
    """Anomaly detection. Labels every problem type in the last few minutes as normal or anomaly, against what is usual."""
    return _run("detect_anomalies", config, pass_incident=False, minutes=minutes)


@tool(response_format="content_and_artifact")
def describe_incident(config: RunnableConfig, incident_id: Optional[str] = None):
    """What happened in one incident: how many file pieces, which problem, since when, with log lines as proof."""
    return _run("describe_incident", config, incident_id)


@tool(response_format="content_and_artifact")
def list_incidents(config: RunnableConfig):
    """List all incidents so far with their ids."""
    return _run("list_incidents", config, pass_incident=False)


@tool(response_format="content_and_artifact")
def search_logs(config: RunnableConfig, text: str, start: Optional[str] = None, end: Optional[str] = None):
    """Search the raw logs for a word, server IP or block id. Times are HH:MM; default is the last 10 minutes."""
    return _run("search_logs", config, pass_incident=False, text=text, start=start, end=end)


@tool(response_format="content_and_artifact")
def inspect_piece(config: RunnableConfig, block: str):
    """The full story of one file piece, given its block id (blk_...)."""
    return _run("inspect_piece", config, pass_incident=False, block=block)


# ------------------------------------------------------------ correlation
@tool(response_format="content_and_artifact")
def find_common_factors(config: RunnableConfig, incident_id: Optional[str] = None):
    """Statistical test of what affected pieces share (server, folder, copied again) far more than healthy pieces."""
    return _run("find_common_factors", config, incident_id)


@tool(response_format="content_and_artifact")
def link_events(config: RunnableConfig, incident_id: Optional[str] = None):
    """Find other events that hit the same pieces or folder, and which came first."""
    return _run("link_events", config, incident_id)


@tool(response_format="content_and_artifact")
def build_timeline(config: RunnableConfig, incident_id: Optional[str] = None):
    """Put an incident's events in time order."""
    return _run("build_timeline", config, incident_id)


@tool(response_format="content_and_artifact")
def find_similar_past(config: RunnableConfig, incident_id: Optional[str] = None):
    """Has this happened before? How often, how long, how big."""
    return _run("find_similar_past", config, incident_id)


# ------------------------------------------------------------ prediction
@tool(response_format="content_and_artifact")
def predict_new_pieces(config: RunnableConfig, minutes: int = 10):
    """Early CatBoost model: which newly created file pieces will probably fail."""
    return _run("predict_new_pieces", config, pass_incident=False, minutes=minutes)


@tool(response_format="content_and_artifact")
def forecast(config: RunnableConfig, incident_id: Optional[str] = None):
    """Will the problem get worse? Trend, and what is likely in the next minutes."""
    return _run("forecast", config, incident_id)


@tool(response_format="content_and_artifact")
def rank_server_risk(config: RunnableConfig, minutes: int = 30):
    """Which storage servers are most at risk right now."""
    return _run("rank_server_risk", config, pass_incident=False, minutes=minutes)


# ------------------------------------------------------------ recommendation
@tool(response_format="content_and_artifact")
def estimate_impact(config: RunnableConfig, incident_id: Optional[str] = None):
    """How bad is it? Pieces affected and whether any data is in danger."""
    return _run("estimate_impact", config, incident_id)


@tool(response_format="content_and_artifact")
def rank_actions(config: RunnableConfig, incident_id: Optional[str] = None):
    """What to do: actions from the runbook that match the evidence, ranked."""
    return _run("rank_actions", config, incident_id)
