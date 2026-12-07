"""python -m backend.agents.log_analysis [abnormal|normal1|normal2|hdfs] [--no-ai]"""
import sys

from . import graph

run = next((a for a in sys.argv[1:] if not a.startswith("-")), "abnormal")
dataset = "hdfs" if run == "hdfs" else "openstack"
for kind, data in graph.stream(run, "--no-ai" not in sys.argv, dataset):
    if kind == "step":
        print(f"[{data['seconds']:5.1f}s] {data['node']:14s} {data['note']}")
    else:
        for f in data["findings"]:
            lead = f"  warned {f['lead_time_s']}s early" if f["lead_time_s"] else ""
            print(f"\n{f['id']} {f['severity'].upper():6s} {f['detected_at'][11:19]} {f['title']} - {f['headline']}{lead}")
            e = f["explanation"]
            print(f"   [{e['source']}] {e['summary']}\n   cause: {e['likely_cause']}\n   next:  {e['next_step']}", e.get("rejected_numbers", ""))
        print("\nkpis:", [(k["label"], k["value"], k["sub"]) for k in data["kpis"]], "| cleared:", len(data["cleared"]), "| ai:", data["ai"])
