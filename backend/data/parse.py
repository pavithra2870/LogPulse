"""Step 1 + 2: ingest raw OpenStack logs and turn every line into clean columns.

Raw line format:
  <log_file> <date> <time> <pid> <LEVEL> <component> [<request ctx>] <message>
e.g.
  nova-compute.log.1.2017-05-16_13:55:31 2017-05-16 00:00:10.302 2931 INFO nova.virt.libvirt.driver [-] [instance: b9..] Instance spawned successfully.
"""
import re

import pandas as pd

from . import config

LINE_RE = re.compile(
    r"^(?P<log_file>\S+) (?P<date>\d{4}-\d\d-\d\d) (?P<time>\d\d:\d\d:\d\d\.\d+) "
    r"(?P<pid>\d+) (?P<level>[A-Z]+) (?P<component>\S+)(?: (?P<rest>.*))?$"
)
INSTANCE_RE = re.compile(r"\[instance: ([0-9a-f-]{36})\]")
HTTP_RE = re.compile(
    r'^(?P<client_ip>\S+) "(?P<http_method>[A-Z]+) (?P<http_path>\S+) HTTP/[\d.]+" '
    r"status: (?P<http_status>\d+) len: (?P<resp_len>\d+) time: (?P<resp_time>[\d.]+)"
)
TOOK_RE = re.compile(r"Took (?P<secs>[\d.]+) seconds to (?P<what>.+?)\.?$")
TOOK_NAMES = {
    "build instance": "build",
    "spawn the instance on the hypervisor": "spawn",
    "destroy the instance on the hypervisor": "destroy",
    "deallocate network for instance": "deallocate_network",
}


def _split_context(rest):
    """'[req-x user tenant - - -] msg' -> (request_id, msg, has_context)."""
    if rest is None:
        return None, "", False
    if rest.startswith("["):
        end = rest.find("]")
        if end != -1:
            ctx = rest[1:end]
            msg = rest[end + 1:].lstrip()
            req = ctx.split()[0] if ctx.startswith("req-") else None
            return req, msg, True
    return None, rest, False


def read_raw_lines():
    """Yield (source, line_no, raw_line) for every line of every raw file."""
    for source, fname in config.RAW_FILES.items():
        with open(config.RAW_DIR / fname, encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh, start=1):
                yield source, i, line.rstrip("\n")


def parse_lines():
    rows, unparsed = [], []
    for source, line_no, raw in read_raw_lines():
        m = LINE_RE.match(raw)
        if not m:
            unparsed.append({"source": source, "line_no": line_no, "raw": raw})
            continue
        d = m.groupdict()
        req, msg, has_ctx = _split_context(d["rest"])
        inst = INSTANCE_RE.search(msg)
        rows.append({
            "source": source,
            "line_no": line_no,
            "log_file": d["log_file"],
            "service": d["log_file"].split(".log")[0],          # nova-api / nova-compute / nova-scheduler
            "timestamp": f"{d['date']} {d['time']}",
            "pid": int(d["pid"]),
            "level": d["level"],
            "component": d["component"],
            "request_id": req,
            "has_context": has_ctx,
            "instance_id": inst.group(1) if inst else None,
            "message": msg,
            "raw": raw,
        })
    df = pd.DataFrame(rows)
    df["timestamp"] = pd.to_datetime(df["timestamp"], format="%Y-%m-%d %H:%M:%S.%f")
    df["is_abnormal_run"] = df["source"].eq("abnormal")
    return df, unparsed


def add_traceback_info(df):
    """ERROR tracebacks are spread over many lines (no request context).
    Mark them and give every multi-line error one incident id."""
    tb = df["level"].eq("ERROR") & ~df["has_context"]
    df["is_traceback_line"] = tb
    is_error = df["level"].isin(["ERROR", "CRITICAL"])
    key = df["source"] + "|" + df["log_file"] + "|" + df["timestamp"].astype(str) + "|" + df["pid"].astype(str)
    df["incident_id"] = None
    df.loc[is_error, "incident_id"] = "INC-" + pd.factorize(key[is_error])[0].astype(str)
    return df


def add_structured_fields(df):
    """Pull numbers out of messages: HTTP status/latency and VM step durations."""
    http = df["message"].str.extract(HTTP_RE)
    for c in ["http_method", "http_path", "client_ip"]:
        df[c] = http[c]
    df["http_status"] = pd.to_numeric(http["http_status"], errors="coerce").astype("Int64")
    df["resp_len"] = pd.to_numeric(http["resp_len"], errors="coerce").astype("Int64")
    df["resp_time"] = pd.to_numeric(http["resp_time"], errors="coerce")

    took = df["message"].str.extract(TOOK_RE)
    df["step_name"] = took["what"].map(TOOK_NAMES)
    df["step_seconds"] = pd.to_numeric(took["secs"], errors="coerce")
    return df


def load_labels():
    text = (config.RAW_DIR / config.LABEL_FILE).read_text(encoding="utf-8")
    ids = re.findall(r"^[0-9a-f-]{36}$", text, flags=re.M)
    return set(ids)
