"""Draw the funnel diagrams from the pipeline outputs:  python -m backend.data.funnels"""
import json
import math

import pandas as pd

from . import config
from .analysis import NORMAL_SOURCES

C = dict(paper="#fbf6ea", rule="#cdbd9a", ink="#2a1f14", mut="#6f5f48", brown="#6b4423", olive="#5f6d1f", must="#c4931f", clay="#a8481f", sand="#e3d3ae")
P = config.ROOT / "data" / "processed"


def draw(name, title, panels):
    """panels: (heading, note, colour, log_scale, [(label, value, reason)], takeaway)"""
    o, y = [], 0

    def text(x, yy, t, size=16, col=C["ink"], w=500, anchor="start"):
        o.append(f'<text x="{x}" y="{yy}" font-size="{size}" fill="{col}" font-weight="{w}" text-anchor="{anchor}">{t}</text>')

    for head, note, col, log, rows, take in panels:
        text(30, y + 44, head, 24, w=800)
        text(30, y + 70, note, 15, C["mut"])
        y += 92
        top = rows[0][1]

        def width(v):
            if v <= 0:
                return 3
            return max(6, 420 * (math.log10(v + 1) / math.log10(top + 1) if log else v / top))

        cx, rh = 490, 64
        for i, (label, v, why) in enumerate(rows):
            w1 = width(v)
            w2 = width(rows[i + 1][1]) if i + 1 < len(rows) else w1
            t, b = y + i * rh, y + i * rh + rh - 6
            o.append(f'<polygon points="{cx - w1 / 2},{t} {cx + w1 / 2},{t} {cx + w2 / 2},{b} {cx - w2 / 2},{b}" fill="{C["clay"] if log and i + 1 == len(rows) else col}"/>')
            text(30, t + 36, label, 17, w=700)
            text(845, t + 36, f"{v:,}", 20, w=800, anchor="end")
            for k, line in enumerate(why):
                text(880, t + (26 if len(why) > 1 else 36) + k * 21, line, 15, C["mut"])
        y += len(rows) * rh + 6
        o.append(f'<rect x="30" y="{y}" width="1340" height="50" rx="6" fill="{C["sand"]}" stroke="{C["rule"]}"/>')
        text(50, y + 31, take, 17, w=700)
        y += 80
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1400 {y}" font-family="\'Work Sans\', \'Segoe UI\', Arial, sans-serif" role="img">'
           f'<title>{title}</title><rect width="1400" height="{y}" fill="{C["paper"]}"/>' + "\n".join(o) + "</svg>\n")
    for d in [config.ROOT / "figures", config.ROOT / "frontend" / "public"]:
        d.mkdir(exist_ok=True)
        (d / name).write_text(svg, encoding="utf-8")


def openstack():
    s = pd.read_parquet(P / "openstack" / "sessions.parquet")
    lines = pd.read_parquet(P / "openstack" / "logs.parquet", columns=["instance_id"])["instance_id"]
    ev = s["event_sequence"].str.split().map(set)
    keep, n = pd.Series(True, index=s.index), {}
    for e in ["E1", "E22", "E9", "E11", "E8"]:
        keep &= ev.map(lambda x: e in x)
        n[e] = int(keep.sum())
    bad = s["label_strict"].eq(1)
    assert (keep & bad).sum() == bad.sum()          # the takeaway below depends on this
    norm = s[s["source"].isin(NORMAL_SOURCES)]["image_to_boot"]
    f = s[bad]["image_to_boot"]
    flag = int(s["flag_slow"].sum())
    draw("funnel-openstack.svg", "OpenStack funnels", [
        ("From all logs to the real failures", "How we narrowed the search. Bar widths use a log scale so the small steps stay visible.", C["brown"], True, [
            ("All log lines", len(lines), ["Everything the cloud wrote: API calls,", "background jobs and VM activity"]),
            ("Lines about a VM", int(lines.notna().sum()), ["Only these name a VM, so only these", "can tell us how one VM behaved"]),
            ("VMs", len(s), ["Grouped about 25 lines into the story", "of each VM"]),
            ("VMs flagged as slow", flag, [f"A boot step far slower than normal; the", f"slowest normal VM took {norm.max():.1f}s"]),
            ("Confirmed failures", int((s["flag_slow"] & bad).sum()), ["All of the labelled failures, with", "one extra alarm"]),
        ], f"{len(lines):,} lines became {flag} alarms, and {int((s['flag_slow'] & bad).sum())} were real. An engineer reads {flag} VM stories instead of every line."),
        ("Where do VMs drop out?", "VMs that reach each stage of their life. Bar widths are to scale.", C["olive"], False, [
            ("VM seen in logs", len(s), ["Every VM named in the logs"]),
            ("Resources claimed", n["E1"], ["A few VMs began before the log did"]),
            ("VM started", n["E22"], ["This is the step that slows in failures"]),
            ("Ready to use", n["E9"], ["No VM is lost here"]),
            ("Shutdown requested", n["E11"], ["A few were still running at the end"]),
            ("Destroyed cleanly", n["E8"], [f"Only {len(s) - n['E8']} incomplete, none a confirmed", "failure"]),
        ], f"All {int(bad.sum())} failed VMs finish every stage. They are slow ({f.min():.0f} to {f.max():.0f}s), not stuck, so we must measure time."),
    ])


def hdfs():
    b = pd.read_parquet(P / "hdfs" / "blocks.parquet")
    dash = P / "hdfs" / "dashboard"
    risky = json.loads((dash / "failures.json").read_text())["rare_events"]
    total = json.loads((dash / "overview.json").read_text())["lines"]
    det = json.loads((dash / "failures.json").read_text())["detectors"][-1]
    bad, calm = b["Label"].eq("Fail"), b[risky].sum(axis=1).eq(0)
    c2, c3, got = b["E5"].ge(2), b["E5"].ge(3), b["E9"].ge(3)
    flag = ~calm | ~got
    a = [int(bad.sum()), int((bad & c2).sum()), int((bad & c2 & c3).sum()), int((bad & c2 & c3 & got).sum()), int((bad & c2 & c3 & got & calm).sum())]
    ok = ~bad
    assert (ok & c2 & c3 & got).sum() == ok.sum()   # the takeaway below depends on this
    draw("funnel-hdfs.svg", "HDFS funnels", [
        ("From all logs to the real failures", "How we narrowed the search. Bar widths use a log scale so the small steps stay visible.", C["brown"], True, [
            ("All log lines", total, ["38.7 hours from a 203-server cluster"]),
            ("Blocks", len(b), ["Grouped about 19 lines into the story", "of each block"]),
            ("Blocks flagged", int(flag.sum()), ["Logged a risky event, or confirmed", "fewer than 3 copies"]),
            ("Real failures", int((flag & bad).sum()), [f"{int((flag & ok).sum()):,} alarms were false, mostly from", "harmless extra copying"]),
        ], f"{total / 1e6:.1f} million lines became {int(flag.sum()):,} alarms. {(flag & bad).sum() / flag.sum():.0%} were real overall, and {det['precision']:.0%} in the test half."),
        ("Where do failed blocks drop out?", "Failed blocks that pass each stage of a healthy write. Bar widths are to scale.", C["olive"], False, [
            ("Failed blocks", a[0], ["Every block labelled as failed"]),
            ("2nd copy started", a[1], [f"{a[0] - a[1]:,} lost: the write went quiet after", "the first copy"]),
            ("3rd copy started", a[2], [f"{a[1] - a[2]:,} lost, nearly all with a write", "exception"]),
            ("All 3 copies received", a[3], [f"Only {a[2] - a[3]:,} lost: once all 3 start, the", "write nearly always finishes"]),
            ("No risky event later", a[4], [f"The other {a[3]:,} hit trouble later, in", "deleting, copying or reporting"]),
        ], f"{(a[0] - a[3]) / a[0]:.0%} of failures drop out while writing. All {int(ok.sum()):,} healthy blocks finish, so a missing copy is an early sign."),
    ])


if __name__ == "__main__":
    openstack()
    hdfs()
    print("wrote funnel-openstack.svg and funnel-hdfs.svg")
