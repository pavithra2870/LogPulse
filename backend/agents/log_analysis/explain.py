"""Explain and verify. The AI only writes words; code has already decided what is wrong.
Any number the AI writes must exist in the finding's facts or log lines, or its text is dropped."""
import hashlib
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor

from .. import mask
from . import config

PLAYBOOK = {  # used when AI is off, unavailable, or fails the check
    "slow_vm_start": ("The step between creating the disk image and starting the VM took far longer than usual.",
                      "Check disk and image speed on the compute server, and watch the next VMs placed there."),
    "stuck_vm_start": ("The VM began creating its disk image and never reported that it was ready.",
                       "Check the hypervisor for this VM and recreate it if it stays stuck."),
    "login_failure": ("The API could not reach the identity service to verify requests.",
                      "Check that the identity service is running and reachable, and what job runs at this time."),
    "traffic_stopped": ("Requests to the API almost stopped.",
                        "Confirm whether clients stopped on purpose. If not, test logging in and creating a VM."),
    "slow_requests": ("API responses were slower than usual for a minute.",
                      "Check API server load and the services it depends on."),
    "recurring_error": ("A periodic cleanup task fails on the same kind of file each time.",
                        "Remove or repair the unreadable instance disk, then rerun the cleanup."),
    "vms_slow": ("The step between creating the disk image and starting the VM took far longer than usual for several VMs.",
                 "Check disk and image speed on the compute server, and hold new VMs there until start times recover."),
    "predicted_failure": ("These blocks behaved in their first minute like blocks that later failed.",
                          "Make sure each of these blocks reaches 3 healthy copies, and check the servers they share."),
    "write_error": ("A server in the write chain threw an exception while receiving the block.",
                    "Check network timeouts and disk health on the servers in the write chain."),
    "stalled_write": ("Blocks were created but their copies were never confirmed in time.",
                      "Check the client and servers that went quiet, and re-copy the blocks."),
    "delete_error": ("Servers were told to delete blocks they did not have, so their records disagree with the manager.",
                     "Compare the block reports of the affected servers with the manager."),
    "unexpected_copy": ("Servers reported copies the manager did not expect.",
                        "Look for late block reports or files deleted while still being written."),
    "empty_packet": ("Servers received empty packets during writes.", "Check the writing client."),
    "copy_failed": ("Copying a block to another server failed or timed out.", "Check the target server and the network to it."),
}


def load_env():
    path = config.ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


def api_keys():
    load_env()
    found = re.findall(r"gsk_[A-Za-z0-9]+", os.environ.get("GROQ_API_KEYS", "") + " " + os.environ.get("GROQ_API_KEY", ""))
    return list(dict.fromkeys(found))        # drop repeated keys


def rules_text(f):
    return {"summary": f["headline"], "likely_cause": PLAYBOOK[f["type"]][0], "next_step": PLAYBOOK[f["type"]][1], "source": "rules"}


def _prompt(f):
    facts = {"title": f["title"], "what": f["headline"], "entity": f["entity"], "severity": f["severity"], "facts": f["facts"]}
    logs = "\n".join(f"{e['time'][11:19]} {e['level']} {e['message']}" for e in f["evidence"])
    return (
        f"You are an on-call engineer's assistant for an {f.get('system', 'OpenStack cloud')}. Explain one finding that code has already detected.\n"
        f"FINDING: {json.dumps(facts)}\nLOG LINES:\n{logs or '(none)'}\n\n"
        "Rules: simple English, short sentences. Use only numbers that appear above, copied exactly, or no numbers at all. Never calculate new numbers such as differences or percentages. "
        "Do not invent causes the logs do not support; say 'possibly' when unsure. "
        "likely_cause must name the step or component to suspect and must not repeat the timings. "
        "summary must use the same timing as the 'what' field, not a different one. "
        "next_step must be something an engineer can do right now, in plain words; do not write shell commands.\n"
        'Reply with only this JSON: {"summary": "what happened, 1 sentence", "likely_cause": "1 sentence", "next_step": "1 concrete action"}'
    )


NUM = re.compile(r"(?<![\w.-])\d+(?:\.\d+)?")


def unsupported_numbers(text, f):
    """Numbers in the AI text that are not in the facts or evidence (rounding allowed)."""
    source = f["headline"] + " " + json.dumps(f["facts"]) + " " + " ".join(e["time"] + " " + e["message"] for e in f["evidence"])
    known = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", source)]
    bad = []
    for tok in NUM.findall(text):
        v = float(tok)
        places = len(tok.split(".")[1]) if "." in tok else 0
        if not any(round(k, places) == v for k in known):
            bad.append(tok)
    return bad


def _cache():
    try:
        return json.loads(config.CACHE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def explain_all(findings):
    """Return (findings with 'explanation', notes about the AI step)."""
    keys = api_keys()
    model = os.environ.get("GROQ_MODEL", config.GROQ_MODEL)
    cache = _cache()
    notes = {"model": model, "from_ai": 0, "from_cache": 0, "rejected": 0, "failed": 0}
    clients = []
    if keys:
        from openai import OpenAI
        clients = [OpenAI(base_url=config.GROQ_BASE, api_key=k, timeout=config.AI_TIMEOUT_S, max_retries=0) for k in keys]

    def one(item):
        i, f = item
        prompt = _prompt(f)
        key = hashlib.sha1((model + prompt).encode()).hexdigest()
        if key in cache:
            return f, key, cache[key], "from_cache"
        if not clients:
            return f, key, None, "failed"
        extra = {"reasoning_effort": "low"} if "gpt-oss" in model else None
        for attempt in range(config.AI_TRIES):      # a rate-limited or bad key -> try the next one
            try:
                r = clients[(i + attempt) % len(clients)].chat.completions.create(
                    model=model, temperature=0.1, max_tokens=1500, extra_body=extra,
                    messages=[{"role": "user", "content": mask.hide(prompt)}])
                found = re.search(r"\{.*\}", r.choices[0].message.content or "", re.S)
                if not found:
                    raise ValueError("no JSON in reply")
                ans = json.loads(found.group(0))
                plain = str.maketrans({"\u2019": "'", "\u2010": "-", "\u2011": "-", "\u202f": " ", "\u00a0": " "})
                return f, key, {k: mask.show(str(ans[k]).translate(plain)).strip() for k in ("summary", "likely_cause", "next_step")}, "from_ai"
            except Exception as e:
                print(f"  AI explanation attempt {attempt + 1} failed for {f['id']}: {type(e).__name__}")
        return f, key, None, "failed"

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(one, enumerate(findings)))
    for f, key, ans, how in results:
        if ans is None:
            f["explanation"] = rules_text(f)
            notes["failed"] += 1
            continue
        bad = unsupported_numbers(" ".join(ans.values()), f)
        if bad:
            f["explanation"] = {**rules_text(f), "rejected_numbers": bad}
            notes["rejected"] += 1
        else:
            f["explanation"] = {**ans, "source": "ai"}
            cache[key] = ans
            notes[how] += 1
    try:
        config.CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    except OSError:
        pass
    return findings, notes
