"""Step 5: write a clear finding (what, normal value, why, proof, action) for each incident."""
import json
import os

import pandas as pd

from agreement import risk
from config import RECOMMENDED_ACTION


def build(df, vm, windows_test, med):
    wmap = windows_test.set_index("minute")
    findings = []
    for _, r in vm[vm.incident].sort_values("first_seen").iterrows():
        lines = df[df.instance_id == r.instance_id].sort_values("timestamp")
        key = lines[lines.content.str.contains("Creating image|spawn|build", case=False, na=False)]
        wm = wmap.loc[r.minute] if r.minute in wmap.index else None
        findings.append({
            "time": str(r.first_seen.floor("s")),
            "service": "nova-compute",
            "instance_id": r.instance_id,
            "what_happened": f"VM took {r.spawn_s:.1f}s to spawn and {r.build_s:.1f}s to build",
            "normal_value": f"{med:.1f}s spawn",
            "z_score": round(float(r.z), 1),
            "risk": risk(r.z),
            "why_flagged": r.reason,
            "vm_isolation_forest_score": round(float(r.vm_if_score), 3),
            "traffic_context": ("normal traffic that minute" if wm is not None and not wm.if_flag
                                else "unusual traffic that minute"),
            "warning_lead_time_s": round(float(r.lead_time_s), 1) if pd.notna(r.lead_time_s) else None,
            "evidence_lines": [f"{t:%H:%M:%S.%f}"[:12] + " " + c[:110]
                               for t, c in zip(key.timestamp.head(3), key.content.head(3))],
            "matches_label": bool(r.labelled),
            "recommended_action": RECOMMENDED_ACTION,
        })
    return findings


def save(findings, out):
    pd.DataFrame(findings).to_csv(os.path.join(out, "findings.csv"), index=False)
    with open(os.path.join(out, "findings.json"), "w") as f:
        json.dump(findings, f, indent=2)
