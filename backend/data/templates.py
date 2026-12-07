"""Match every message to a log template ("event type").

1. First try loghub's 43 hand-made OpenStack templates (E1..E43).
2. Messages that match none of them get an automatic template by masking
   ids / numbers / paths (ids N1, N2, ... ordered by frequency).
3. Lines inside a Python traceback all get one template: TB.
"""
import re

import pandas as pd

from . import config

MASKS = [
    (re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"), "<*>"),
    (re.compile(r"\b[0-9a-f]{32,40}\b"), "<*>"),
    (re.compile(r"(/[\w.\-]+)+/?"), "<*>"),
    (re.compile(r"\b\d+(\.\d+)?\b"), "<*>"),
]


def load_loghub_templates():
    t = pd.read_csv(config.LOGHUB_TEMPLATES)
    compiled = []
    for eid, tpl in zip(t["EventId"], t["EventTemplate"]):
        parts = [re.escape(p) for p in tpl.split("<*>")]
        compiled.append((eid, tpl, re.compile("^" + "(.*?)".join(parts) + "$")))
    return compiled


def mask_message(msg):
    for rx, rep in MASKS:
        msg = rx.sub(rep, msg)
    return re.sub(r"(<\*>[\s,:]*)+<\*>", "<*>", msg).strip()


def assign_templates(df):
    compiled = load_loghub_templates()
    ids, tpls, origin = [], [], []
    for msg, is_tb in zip(df["message"], df["is_traceback_line"]):
        if is_tb:
            ids.append("TB"); tpls.append("Python traceback line (part of an ERROR incident)"); origin.append("traceback")
            continue
        for eid, tpl, rx in compiled:
            if rx.match(msg):
                ids.append(eid); tpls.append(tpl); origin.append("loghub")
                break
        else:
            ids.append(None); tpls.append(mask_message(msg)); origin.append("auto")
    df["template_id"], df["template"], df["template_origin"] = ids, tpls, origin

    # number the automatic templates N1, N2, ... by how often they appear
    auto = df["template_origin"].eq("auto")
    order = df.loc[auto, "template"].value_counts().index
    auto_ids = {tpl: f"N{i + 1}" for i, tpl in enumerate(order)}
    df.loc[auto, "template_id"] = df.loc[auto, "template"].map(auto_ids)
    return df
