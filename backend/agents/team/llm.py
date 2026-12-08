"""The chat model behind the agents (Groq). Tries the next key or model if one is busy; raises Unavailable if all fail."""
import threading
import time

from langchain_groq import ChatGroq

from backend.agents import mask
from backend.agents.log_analysis.explain import api_keys

MODELS = [("qwen/qwen3.8-27b", {"reasoning_effort": "none"}), ("openai/gpt-oss-120b", {"reasoning_effort": "low"}), ("openai/gpt-oss-20b", {"reasoning_effort": "low"})]
OFF = False                 # True = run the whole team without any chat AI
_dead, _cool, _lock = set(), {}, threading.Lock()
USAGE = {"calls": 0, "tokens": 0, "failures": 0}


PLAIN = str.maketrans({"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"', "\u2010": "-", "\u2011": "-", "\u2014": ", ", "\u202f": " ", "\u00a0": " ", "\u2248": "about "})


class Unavailable(Exception):
    pass


def private(m):
    """A copy of a message with every server address hidden."""
    update = {"content": mask.hide(m.content), "additional_kwargs": {}}
    if getattr(m, "tool_calls", None):
        update["tool_calls"] = [{**c, "args": mask.hide(c["args"])} for c in m.tool_calls]
    return m.model_copy(update=update)


def ask(messages, tools=None, max_tokens=600, models=None):
    """One call to the chat model. tools = LangChain tools it may choose from."""
    if OFF:
        raise Unavailable("AI is switched off")
    tries, messages = 0, [private(m) for m in messages]
    for model, kw in models or MODELS:
        for key in api_keys():
            if key in _dead or _cool.get((key, model), 0) > time.time():
                continue
            tries += 1
            if tries > 8:
                raise Unavailable("too many attempts")
            try:
                m = ChatGroq(model=model, api_key=key, temperature=0, max_tokens=max_tokens, max_retries=0, timeout=25, **kw)
                r = (m.bind_tools(tools) if tools else m).invoke(messages)
                if isinstance(r.content, str):
                    r.content = mask.show(r.content.translate(PLAIN).replace(" ,", ",").replace("**", ""))
                for c in getattr(r, "tool_calls", None) or []:
                    c["args"] = mask.show(c["args"])
                r.additional_kwargs = {}
                with _lock:
                    USAGE["calls"] += 1
                    USAGE["tokens"] += (r.usage_metadata or {}).get("total_tokens", 0)
                return r
            except Exception as e:
                name = type(e).__name__
                with _lock:
                    USAGE["failures"] += 1
                    if "Authentication" in name or "PermissionDenied" in name:
                        _dead.add(key)
                    else:
                        _cool[(key, model)] = time.time() + (600 if "per day" in str(e) else 20 if "RateLimit" in name else 5)
    raise Unavailable("no model answered")
