"""
LogPulse - Milestone 2. Run this file; it loads the data, calls the agent and saves the results.

    python main.py <folder with structured_logs.csv + anomaly_labels.txt> [--robustness] [--out <results folder>]

Results go to --out if given; otherwise to an "m2_out" folder NEXT TO the input folder
(input C:\logpulse\m2_inputs  ->  results C:\logpulse\m2_out).

Files (one job each):
    loader.py            read the logs and the labels
    features.py          per-minute and per-VM numbers
    detector_spawn.py    Detector A: slow-spawn z-score rule
    detector_iforest.py  Detectors B and C: Isolation Forest (per minute, per VM)
    agreement.py         normal spike vs real incident
    early_warning.py     how many seconds early could we warn?
    error_spikes.py      error / warning spike check
    evidence.py          findings with proof and a recommended action
    evaluate.py          precision/recall and robustness checks
    agent.py             the Log Analysis Agent (runs all of the above in order)
    config.py            every threshold in one place

Needs: pip install pandas numpy scikit-learn
Output: findings.csv/json, vm_scores.csv, windows.csv, summary.txt
"""
import argparse
import os

import evaluate
import evidence
import loader
from agent import LogAnalysisAgent
from config import EXTREME_Z, Z_THRESHOLD


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--z", type=float, default=Z_THRESHOLD)
    ap.add_argument("--extreme", type=float, default=EXTREME_Z)
    ap.add_argument("--robustness", action="store_true", help="also run the extra checks")
    ap.add_argument("--out", default=None, help="where to save the results")
    a = ap.parse_args()
    out = a.out or os.path.join(os.path.dirname(os.path.abspath(a.folder)), "m2_out")
    os.makedirs(out, exist_ok=True)

    df, labels = loader.load(a.folder)
    r = LogAnalysisAgent(a.z, a.extreme).run(df, labels)
    vt, findings = r["vm_scores"], r["findings"]
    evidence.save(findings, out)
    vt.to_csv(os.path.join(out, "vm_scores.csv"), index=False)
    r["windows"].to_csv(os.path.join(out, "windows.csv"), index=False)

    b, ew, es = r["baseline"], r["early_warning"], r["error_spikes"]
    lines = [f"Baseline spawn: median {b['spawn_median_s']:.1f}s, robust sd {b['spawn_sd_s']:.2f}s",
             f"Incidents raised: {len(findings)} (VMs scored: {len(vt)})", "", "Scores on the abnormal log:"]
    for name, m in r["scoreboard"].items():
        lines.append(f"  {name}: caught {m['caught']}/{m['total']}, false alarms {m['false_alarms']}, "
                     f"precision {m['precision']}, recall {m['recall']}, F1 {m['f1']}")
    hit = vt[vt.incident & vt.labelled]
    lines += ["", f"Early warning: alarm fires {ew['alarm_at_s']:.1f}s into a spawn "
              f"({ew['normal_vms_over']} normal VMs would have crossed it).",
              "  Warning ahead of spawn finishing (seconds): " +
              ", ".join(f"{x.instance_id[:8]}={x.lead_time_s:.1f}" for x in hit.itertuples()),
              "", "Error / warning spike check:",
              f"  warnings per minute in normal logs: {es['normal_warnings_per_min']:.0f}",
              f"  abnormal-log minutes with a warning spike: {es['abnormal_minutes_with_warning_spike']} "
              f"of {es['abnormal_minutes']} (max z {es['max_warning_z']})",
              f"  ERROR/CRITICAL lines per log: {es['error_lines_per_source']}",
              f"  most common warning: {es['most_common_warning']}"]
    if a.robustness:
        lines += ["", "Robustness: which features are needed?"]
        for k, m in evaluate.ablation(r["vm_table"]).items():
            lines.append(f"  {k}: caught {m['caught']}/{m['total']}, false alarms {m['false_alarms']}")
        h = evaluate.held_out_normal(r["vm_table"])
        lines += ["", f"Robustness: false alarms on held-out normal log ({h['vms_tested']} VMs): "
                  f"spawn rule {h['spawn_rule_flags']}, Isolation Forest {h['iforest_flags']}, "
                  f"both agree {h['both_agree_flags']}"]
    text = "\n".join(lines)
    with open(os.path.join(out, "summary.txt"), "w") as f:
        f.write(text)
    print(text)
    print("\nFindings:")
    for f in findings:
        print(f"  {f['time']}  {f['instance_id'][:8]}  z={f['z_score']:<5} {f['risk']:<6} "
              f"early by {f['warning_lead_time_s']}s  label={f['matches_label']}")
    print(f"\nSaved to {out}")


if __name__ == "__main__":
    main()
