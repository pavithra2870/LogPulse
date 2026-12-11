import { useState } from "react";
import { useFetch, useSections } from "../api.js";
import { BarList, TimeSeries } from "../charts.jsx";
import { compact, dt, hhmm, int, pct, sec, ts } from "../format.js";
import { Card, Loading, PageHead, Seg } from "../ui.jsx";

const Answer = ({ children }) => <p className="answer">{children}</p>;

/* ================= OpenStack ================= */
const RUNS = [{ value: "normal2", label: "Normal run 2" }, { value: "normal1", label: "Normal run 1" }, { value: "abnormal", label: "Failure run" }];
const RUN_ANSWER = {
  normal2: "Steady all night. At 06:25 the login service fails, and activity drops by 70% until the log ends.",
  normal1: "Steady at about 136 lines a minute.",
  abnormal: "It looks just like a normal run. How busy the cloud is does not reveal these failures.",
};
const SERVICE = { "nova-compute": "Compute: runs the VMs", "nova-api": "API: takes requests", "nova-scheduler": "Scheduler: picks a server" };
const PLAIN = {
  E25: "Someone asked for information", E26: "Someone sent a command", E24: "Someone deleted something", E34: "Checking a disk image", E35: "Disk image is in use",
  E27: "Listing active disk images", E21: "VM resumed", E7: "VM is still starting, skip check", E42: "Unknown disk image (harmless warning)",
  E36: "Disk image could be removed", E12: "VM finished building", E15: "VM finished starting", E23: "VM stopped",
};
export default function Explore() {
  const [d, err] = useSections("timeline", "services", "templates", "latency", "overview");
  const [run, setRun] = useState("normal2");
  if (!d) return <Loading err={err} />;
  const { overview: o } = d;
  const rows = d.timeline.rows.filter((r) => r.source === run).map((r) => ({ ...r, x: ts(r.minute), y: r.lines }));
  const L = o.levels;
  const runs = RUNS.map((r) => ({ label: r.label, value: d.latency.by_source[r.value].p50, color: r.value === "abnormal" ? "var(--clay)" : "var(--brown)" }));
  return (
    <div className="stack">
      <PageHead title="Explore the logs">Four simple questions about how the cloud behaves.</PageHead>

      <Card title="1. How busy is the cloud?" right={<Seg value={run} options={RUNS} onChange={setRun} />}>
        <Answer>{RUN_ANSWER[run]}</Answer>
        <TimeSeries rows={rows} yFmt={int} xFmt={hhmm} marks={run === "normal2" ? [{ x: ts("2017-05-17T06:25:00"), label: "06:25 login service fails" }] : []}
          tipFmt={(r) => <><b>{dt(r.minute)}</b> · {int(r.y)} log lines</>} />
        <p className="small muted">Height = log lines written each minute.</p>
      </Card>

      <div className="grid g2">
        <Card title="2. Who writes the logs?">
          <Answer>Two services write almost everything, half each.</Answer>
          <BarList items={d.services.services.map((s) => ({ label: SERVICE[s.service] || s.service, value: s.lines })).sort((a, b) => b.value - a.value)} fmt={(v) => pct(v / o.total_lines)} />
        </Card>
        <Card title="3. Do requests get slower in the failure run?">
          <Answer>No. A typical request takes the same time in every run.</Answer>
          <BarList items={runs} fmt={(v) => sec(v, 2)} />
        </Card>
      </div>

      <Card title="4. What do the messages say?">
        <Answer>{pct((L.INFO || 0) / o.total_lines)} are routine information. The failure run has no errors at all, so errors cannot be our signal.</Answer>
        <div className="grid g2">
          <div>
            <h3>How serious they are</h3>
            <table><tbody>
              {[["Information", L.INFO, "Normal activity"], ["Warning", L.WARNING, "98% are one harmless message"], ["Error or critical", (L.ERROR || 0) + (L.CRITICAL || 0), "Only 12 separate incidents"]].map(([n, v, w]) => (
                <tr key={n}><td><b>{n}</b></td><td className="num">{int(v)}</td><td className="muted">{w}</td></tr>))}
            </tbody></table>
          </div>
          <div>
            <h3>The most common ones</h3>
            <BarList items={d.templates.templates.slice(0, 6).map((t) => ({ label: PLAIN[t.template_id] || t.template, value: t.count, title: t.template }))} fmt={int} />
          </div>
        </div>
      </Card>
    </div>
  );
}

/* ================= HDFS ================= */
const PHASE = { writing: "#8c4a12", reading: "#7d9420", cleanup: "#dfa31c" };
const VIEW = [{ value: "lines", label: "All activity" }, { value: "problems", label: "Problems only" }];
export function HExplore() {
  const { data: t, err } = useFetch("/api/hdfs/section/timeline");
  const { data: e } = useFetch("/api/hdfs/section/events");
  const { data: o } = useFetch("/api/hdfs/section/overview");
  const { data: c } = useFetch("/api/hdfs/section/clusters");
  const [view, setView] = useState("lines");
  if (!t || !e || !o) return <Loading err={err} />;
  const rows = t.rows.map((r) => ({ ...r, x: ts(r.t), y: r[view] }));
  const phases = c?.phases;
  const phaseAt = new Map(phases?.windows.map((w) => [w.t, w.key]));
  const phaseName = (r) => phases?.kinds.find((k) => k.key === phaseAt.get(r.t))?.name;
  const top = rows.reduce((a, b) => (b.lines > a.lines ? b : a));
  const pick = ["E7", "E13", "E27", "E28", "E20", "E25", "E4", "E5"].map((id) => e.events.find((x) => x.id === id));
  return (
    <div className="stack">
      <PageHead title="Explore the logs">Two simple questions about how the storage cluster behaves.</PageHead>

      <Card title="1. Does a busy period mean trouble?" right={<Seg value={view} options={VIEW} onChange={setView} />}>
        <Answer>{view === "lines" ? "No. The tallest spike is only a routine cleanup of old files. The red dots are the real trouble." : "Problems come in bursts. The red dots are where problems grew much faster than activity."}</Answer>
        <TimeSeries rows={rows} height={260} yFmt={compact} xFmt={dt} marks={view === "lines" ? [{ x: top.x, label: "Routine cleanup: harmless" }] : []}
          strip={phases && ((r) => PHASE[phaseAt.get(r.t)])}
          tipFmt={(r) => <><b>{dt(r.t)}</b> · {int(r.lines)} lines, {int(r.problems)} problems{phaseName(r) ? ` · ${phaseName(r)}` : ""}</>} />
        <p className="small muted">Height = {view === "lines" ? "log lines" : "problem messages"} every 10 minutes.</p>
        {phases && (<>
          <div className="legend mt">
            {phases.kinds.map((k) => <span key={k.key}><i className="swatch" style={{ background: PHASE[k.key] }} />{k.name} · {int(k.windows)} windows</span>)}
            <span><i className="swatch" style={{ background: "var(--sunk)" }} />Too quiet to tell</span>
          </div>
          <p className="small muted mt">The colour strip is what the cluster was doing. We did not tell it: k-means clustering grouped the 10-minute windows by their mix of messages and found {phases.k} kinds.</p>
        </>)}
        <div className="grid g2 mt">
          <div className="callout"><b>{dt(top.t)}: looks bad, is fine.</b> {int(top.lines)} lines, {pct(top.deletes / top.lines, 0)} of them routine deletes.</div>
          <div className="callout crit"><b>{dt(t.spikes[0].start)}: looks fine, is bad.</b> Only {int(t.spikes[0].lines)} lines, but {int(t.spikes[0].problems)} problems.</div>
        </div>
      </Card>

      <Card title="2. Which messages mean trouble?">
        <Answer>When a block logs one of these, how often did that block fail? Long bar = take it seriously. Short bar = ignore it.</Answer>
        <BarList items={pick.map((x) => ({ label: x.name, value: x.risk, title: x.template, color: x.risk > 0.9 ? "var(--clay)" : x.risk > 0.5 ? "var(--mustard)" : "var(--normal)" }))} fmt={(v) => pct(v, 0)} />
        <p className="small muted mt">The average block fails {pct(o.failed / o.blocks)} of the time. “{pick[6].name}” is the most common warning, yet it is no worse than average.</p>
        <details className="mt"><summary>See all 29 message types</summary>
          <div className="table-wrap mt" style={{ maxHeight: 420 }}><table>
            <thead><tr><th>Message</th><th className="num">Times seen</th><th className="num">Blocks that failed</th></tr></thead>
            <tbody>{[...e.events].sort((a, b) => b.risk - a.risk).map((x) => <tr key={x.id}><td>{x.name}</td><td className="num">{int(x.lines)}</td><td className="num">{pct(x.risk, 0)}</td></tr>)}</tbody>
          </table></div>
        </details>
      </Card>
    </div>
  );
}
