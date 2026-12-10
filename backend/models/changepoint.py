"""Can a change-point detector warn before a problem crosses its alert level?

    python -m backend.models.changepoint       (needs live.db)

Poisson CUSUM, per problem type, once a minute: add how far the count is above what a doubled rate
would explain, never go below zero, and raise a flag when the total passes a limit. The settings
(look for a doubling, limit 10) were fixed before looking at the replay.

A flag is useful if the live detector then declares that problem unusual within 15 minutes.
"""
import json
import math

from backend import config
from backend.live import detector as D
from backend.live.engine import ENGINE

SHIFT, LIMIT, FLOOR = 2.0, 10.0, 0.5      # look for a doubling; flag at 10; assume at least 0.5 a minute as usual
AHEAD = 900


def main():
    ENGINE.run_until("2008-11-11 11:17:00")
    base = ENGINE.assets()[0]["kinds"]
    kinds = [k for k in D.TITLES if k != "mass_cleanup"]
    new = {}
    import sqlite3
    db = sqlite3.connect(f"file:{(config.HDFS_OUT / 'live.db').as_posix()}?mode=ro", uri=True)
    for minute, n in db.execute("select minute,new_blocks from minutes"):
        new[D.calendar.timegm(D.time.strptime(minute, "%Y-%m-%d %H:%M:%S")) // 60] = n

    onsets = {k: [] for k in kinds}                    # when the live detector declared the problem unusual
    for i in ENGINE.incidents:
        for k, v in i["kinds"].items():
            onsets[k].append(v["first"])

    report = {"settings": {"shift": SHIFT, "limit": LIMIT}, "kinds": {}}
    total = {"onsets": 0, "earlier": 0, "flags": 0, "useless": 0, "lead": []}
    for k in kinds:
        counts = {}
        for s in ENGINE.by_kind.get(k, []):
            counts[s["t"] // 60] = counts.get(s["t"] // 60, 0) + 1
        score, flags, on = 0.0, [], False
        for m in range(ENGINE.start_time // 60 + 1, ENGINE.clock // 60):
            usual = max(FLOOR, base.get(k, {}).get("median_per_1000", 0) * new.get(m, 0) / 1000)
            allowance = usual * (SHIFT - 1) / math.log(SHIFT)
            score = max(0.0, score + counts.get(m, 0) - allowance)
            if score >= LIMIT and not on:
                flags.append((m + 1) * 60)              # known once the minute has finished
                on = True
            if score == 0:
                on = False
            score = min(score, 3 * LIMIT)
        lead = []
        for t in onsets[k]:
            before = [f for f in flags if t - AHEAD <= f < t]
            if before:
                lead.append(int(t - min(before)))
        useless = sum(not any(f - 120 <= t <= f + AHEAD for t in onsets[k]) for f in flags)
        report["kinds"][k] = {"title": D.TITLES[k], "unusual_times": len(onsets[k]), "warned_earlier": len(lead), "lead_seconds": lead, "flags": len(flags), "flags_with_nothing_after": useless}
        total["onsets"] += len(onsets[k])
        total["earlier"] += len(lead)
        total["flags"] += len(flags)
        total["useless"] += useless
        total["lead"] += lead
        print(f"  {D.TITLES[k]:34s} unusual {len(onsets[k])}x  warned earlier {len(lead)}  lead {lead}  flags {len(flags)}, of them {useless} led to nothing")
    total["median_lead_seconds"] = sorted(total["lead"])[len(total["lead"]) // 2] if total["lead"] else None
    report["total"] = total
    print("  total:", total)
    (config.HDFS_AGENT_OUT / "changepoint.json").write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
