"""Check AI text against the evidence: every number, time, server, file piece and folder must come from a tool."""
import json
import re

from backend.agents import mask

ENTITY = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}|blk_-?\d+|/[\w/.-]*\w|INC-\d+", re.I)
TIME = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b")
NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")
CAUSE = re.compile(r"\b(caused by|was caused|is caused|the root cause is|because of|because (the |a )?(mass )?cleanup)\b", re.I)


def problems(text, evidence, allow_small=2):
    """List of claims in text that the evidence does not support. evidence = any JSON-able data or strings."""
    src = evidence if isinstance(evidence, str) else json.dumps(evidence, default=str)
    src = src.replace("\\u202f", " ")
    low, bad = src.lower(), [m.group() for m in mask.ALIAS.finditer(text)]      # an address the model made up
    for e in ENTITY.findall(text):
        if e.lower().rstrip(".") not in low:
            bad.append(e)
    rest = ENTITY.sub(" ", text)
    for t in TIME.findall(rest):
        if t not in src and t.zfill(5) not in src:
            bad.append(t)
    rest = TIME.sub(" ", rest)
    known = {float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", src) if x.replace(",", "").replace(".", "", 1).isdigit()}
    for tok in NUMBER.findall(rest):
        v = tok.replace(",", "").rstrip(".")
        try:
            x = float(v)
        except ValueError:
            continue
        places = len(v.split(".")[1]) if "." in v else 0
        if x <= allow_small or any(round(k, places) == x for k in known):
            continue
        bad.append(tok)
    return bad


def certain_cause(text):
    return bool(CAUSE.search(text))
