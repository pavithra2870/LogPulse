import { useEffect, useMemo, useRef, useState } from "react";
import { int, ts } from "../format.js";
import { Badge, Card, Kpi, PageHead, Seg } from "../ui.jsx";

const RUNS = [{ value: "abnormal", label: "Failure run" }, { value: "normal2", label: "Normal run 2" }, { value: "normal1", label: "Normal run 1" }];
const END_STEPS = [["decide", "Decide"], ["explain", "Explain (Groq)"], ["verify", "Verify"]];
const STEPS = {
  openstack: [["load", "Load logs"], ["vm_checks", "VM checks"], ["system_checks", "System checks"], ...END_STEPS],
  hdfs: [["load", "Load logs"], ["live_rules", "Live rules"], ["early_model", "Early model"], ...END_STEPS],
};
const INTRO = {
  openstack: "Reads the cloud logs, raises alerts as problems happen, and explains each one with proof.",
  hdfs: "Reads the storage logs, predicts failing blocks within a minute, groups problems into alerts and explains them with proof.",
};
const SPEEDS = [{ value: 1, label: "1 min/s" }, { value: 5, label: "5 min/s" }, { value: 30, label: "30 min/s" }];

const clockText = (ms) => new Date(ms).toLocaleTimeString("en-GB");
const dayText = (ms) => new Date(ms).toLocaleDateString("en-GB", { day: "numeric", month: "short" });

function Replay({ volume, findings, start, end, clock, onSeek, selected, onSelect }) {
  const W = 1000, H = 150, base = H - 22;
  const max = Math.max(...volume.map((v) => v.lines)) || 1;
  const x = (t) => ((t - start) / (end - start || 1)) * W;
  const y = (v) => base - (v / max) * (base - 26);
  const path = (rows) => rows.map((v, i) => `${i ? "L" : "M"}${x(ts(v.t)).toFixed(1)},${y(v.lines).toFixed(1)}`).join("");
  const seen = volume.filter((v) => ts(v.t) <= clock);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", display: "block", cursor: "pointer", overflow: "visible" }} role="img" aria-label="Log activity over time with agent alerts"
      onClick={(e) => { const r = e.currentTarget.getBoundingClientRect(); onSeek(start + ((e.clientX - r.left) / r.width) * (end - start)); }}>
      <path d={path(volume)} fill="none" stroke="var(--rule)" strokeWidth="1" />
      <path d={path(seen)} fill="none" stroke="var(--brown)" strokeWidth="1.5" />
      <line x1={x(clock)} x2={x(clock)} y1="8" y2={base} stroke="var(--ink)" strokeWidth="1.5" />
      <line x1="0" x2={W} y1={base} y2={base} stroke="var(--rule)" />
      {findings.filter((f) => ts(f.detected_at) <= clock).map((f) => (
        <g key={f.id} onClick={(e) => { e.stopPropagation(); onSelect(f.id); }}>
          <circle cx={x(ts(f.detected_at))} cy="14" r={selected === f.id ? 9 : 6} fill={f.severity === "high" ? "var(--clay)" : f.severity === "medium" ? "var(--mustard)" : "var(--normal)"} stroke="var(--card)" strokeWidth="2" />
        </g>
      ))}
      <text x="0" y={H - 4} fontSize="12" fill="var(--ink-2)">{clockText(start).slice(0, 5)}</text>
      <text x={W} y={H - 4} fontSize="12" fill="var(--ink-2)" textAnchor="end">{clockText(end).slice(0, 5)}</text>
    </svg>
  );
}

function Detail({ f, clock, onFinish }) {
  if (!f) return <div className="empty">Alerts appear here as the replay reaches them.</div>;
  const done = !f.confirmed_at || clock >= ts(f.confirmed_at);
  const e = f.explanation;
  const members = (f.members || []).filter((m) => ts(m.detected_at) <= clock);
  return (
    <div className="stack" style={{ gap: 12 }}>
      <div>
        <div className="row">
          <Badge kind={f.severity}>{f.severity}</Badge>
          {done && <Badge kind="neutral">{f.confidence} confidence</Badge>}
          {done && f.truth_note && <Badge kind="fail">{f.truth_note}</Badge>}
          {done && f.labelled === true && <Badge kind="fail">confirmed failure in labels</Badge>}
          {done && f.labelled === false && <Badge kind="neutral">not in labels</Badge>}
        </div>
        <h2 style={{ marginTop: 8 }}>{f.title}</h2>
        <p className="answer" style={{ marginBottom: 0 }}>{done ? f.headline : f.alert_text}</p>
      </div>
      {done ? (
        <>
          {f.lead_time_s != null && <div className="callout"><b>Warned {f.lead_time_s}s before the VM finished starting.</b> Alert at {clockText(ts(f.detected_at))}, VM ready at {clockText(ts(f.confirmed_at))}.</div>}
          <div>
            <div className="row" style={{ marginBottom: 6 }}><h3>Explanation</h3><Badge kind={e.source === "ai" ? "good" : "neutral"}>{e.source === "ai" ? "written by AI, numbers checked" : "written by rules"}</Badge></div>
            <p><b>What:</b> {e.summary}</p>
            <p><b>Possible cause:</b> {e.likely_cause}</p>
            <p><b>Next step:</b> {e.next_step}</p>
          </div>
        </>
      ) : (
        <div className="callout crit spread"><span>{f.pending_note || "Still starting. The agent has raised the alarm before knowing how this ends."}</span><button className="btn" onClick={onFinish}>Show how it ended</button></div>
      )}
      {members.length > 0 && (
        <table>
          <thead><tr><th>VM</th><th>Alert raised</th><th className="num">Start time</th><th className="num">Warned early by</th><th>Labels</th></tr></thead>
          <tbody>{members.map((m) => {
            const over = clock >= ts(m.confirmed_at);
            return (
              <tr key={m.vm}><td className="mono">{m.vm}</td><td className="mono">{m.detected_at.slice(11, 19)}</td>
                <td className="num">{over ? `${m.start_seconds}s` : "starting…"}</td><td className="num">{over && m.lead_time_s != null ? `${m.lead_time_s}s` : "–"}</td>
                <td>{over ? (m.labelled ? <Badge kind="fail">failure</Badge> : <Badge kind="neutral">not labelled</Badge>) : ""}</td></tr>
            );
          })}</tbody>
        </table>
      )}
      <div>
        <h3 style={{ marginBottom: 6 }}>Proof from the logs</h3>
        <div className="loglines" style={{ maxHeight: 220 }}>
          {f.evidence.filter((l) => ts(l.time) <= Math.max(clock, ts(f.detected_at))).map((l, i) => (
            <div key={i} className="logline" style={{ gridTemplateColumns: "90px 70px 1fr" }}>
              <span className="ts">{l.time.slice(11, 23)}</span><span className={`lvl lvl-${l.level}`}>{l.level}</span><span>{l.who && <b>{l.who} </b>}{l.message.replace(/^\[instance: [0-9a-f-]{36}\]\s*/, "")}</span>
            </div>
          ))}
          {!f.evidence.length && <div className="logline" style={{ gridTemplateColumns: "1fr" }}>No single log line: the signal is what is missing.</div>}
        </div>
        <p className="small muted" style={{ marginTop: 6 }}>Found by: {f.detectors.join(", ")}</p>
      </div>
    </div>
  );
}

export default function Agent({ dataset }) {
  const hdfs = dataset === "hdfs";
  const [run, setRun] = useState(hdfs ? "test" : "abnormal");
  const [useAI, setUseAI] = useState(true);
  const [steps, setSteps] = useState({});
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [clock, setClock] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(5);
  const [selected, setSelected] = useState(null);
  const source = useRef(null);

  const start = result ? ts(result.stats.start) : 0;
  const end = result ? ts(result.stats.end) : 0;
  const findings = result?.findings || [];

  const reset = () => { source.current?.close(); setSteps({}); setResult(null); setBusy(false); setError(null); setPlaying(false); setSelected(null); };
  useEffect(() => () => source.current?.close(), []);

  const startRun = () => {
    reset();
    setBusy(true);
    const es = new EventSource(`/api/agent/stream?dataset=${dataset}&run=${run}&ai=${useAI}`);
    source.current = es;
    es.addEventListener("step", (m) => { const s = JSON.parse(m.data); setSteps((p) => ({ ...p, [s.node]: s })); });
    es.addEventListener("result", (m) => { const r = JSON.parse(m.data); es.close(); setResult(r); setBusy(false); setClock(ts(r.stats.start)); setPlaying(true); });
    es.addEventListener("failed", (m) => { es.close(); setBusy(false); setError(JSON.parse(m.data).message); });
    es.onerror = () => { es.close(); setBusy(false); setError("Lost connection to the backend. Is it running, and was it restarted after the agent was added?"); };
  };

  useEffect(() => {
    if (!playing) return;
    const id = setInterval(() => setClock((c) => Math.min(end, c + speed * 60000 * 0.1)), 100);
    return () => clearInterval(id);
  }, [playing, speed, end]);
  useEffect(() => { if (playing && clock >= end) setPlaying(false); }, [clock, end, playing]);

  const visible = useMemo(() => findings.filter((f) => ts(f.detected_at) <= clock), [result, clock]);
  const newest = visible[visible.length - 1];
  useEffect(() => { if (playing && newest) setSelected(newest.id); }, [newest?.id]);
  const current = visible.find((f) => f.id === selected) || newest;
  const next = findings.find((f) => ts(f.detected_at) > clock);
  const jump = () => { setPlaying(false); setClock(ts(next.detected_at)); setSelected(next.id); };

  const download = () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], { type: "application/json" }));
    const a = Object.assign(document.createElement("a"), { href: url, download: `findings-${result.run}.json` });
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="stack">
      <PageHead title={`Log analysis agent · ${hdfs ? "HDFS" : "OpenStack"}`}>{INTRO[dataset]}</PageHead>

      <Card>
        <div className="row" style={{ justifyContent: "space-between" }}>
          <div className="row">
            {hdfs ? <span className="chip">Test period: last 20% of the log, unseen by the models</span> : <Seg value={run} options={RUNS} onChange={(v) => { reset(); setRun(v); }} />}
            <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={useAI} onChange={(e) => setUseAI(e.target.checked)} /> AI explanations</label>
          </div>
          <button className="btn" onClick={startRun} disabled={busy}>{busy ? "Running…" : result ? "Run again" : "Run agent"}</button>
        </div>
        <div className="flow">
          {STEPS[dataset].map(([id, label]) => (
            <div key={id} className={`node ${steps[id] ? "done" : busy ? "wait" : ""}`}>
              <b>{label}</b>
              <span>{steps[id]?.note || (busy ? "waiting" : "")}</span>
            </div>
          ))}
        </div>
        {error && <div className="callout crit mt">{error}</div>}
      </Card>

      {result && (
        <>
          <Card title="Live replay" sub="The logs play in time order. Each dot is the moment the agent raised an alert."
            right={<div className="row"><span className="clock">{dayText(clock)} {clockText(clock)}</span></div>}>
            <Replay volume={result.volume} findings={findings} start={start} end={end} clock={clock} selected={current?.id} onSelect={setSelected}
              onSeek={(t) => { setPlaying(false); setClock(Math.max(start, Math.min(end, t))); }} />
            <div className="row mt">
              <button className="btn" onClick={() => { if (clock >= end) setClock(start); setPlaying(!playing); }}>{playing ? "Pause" : clock >= end ? "Replay" : "Play"}</button>
              <button className="btn" onClick={jump} disabled={!next}>Next alert</button>
              <button className="btn" onClick={() => { setPlaying(false); setClock(end); }}>Show all</button>
              <Seg value={speed} options={SPEEDS} onChange={setSpeed} />
              <span className="small muted">{visible.length} of {findings.length} alerts so far</span>
            </div>
          </Card>

          <div className="agent-grid">
            <Card title="Alerts">
              {!visible.length && <p className="muted">{findings.length ? "No alerts yet." : "The agent found no problems in this run."}</p>}
              <div className="stack" style={{ gap: 8 }}>
                {[...visible].reverse().map((f) => (
                  <button key={f.id} className={`alert ${f.severity} ${current?.id === f.id ? "on" : ""}`} onClick={() => setSelected(f.id)}>
                    <span className="spread"><b>{f.title}</b><span className="mono small">{f.detected_at.slice(11, 19)}</span></span>
                    <span className="small">{!f.confirmed_at || clock >= ts(f.confirmed_at) ? f.headline : f.alert_text}</span>
                  </button>
                ))}
              </div>
            </Card>
            <Card title="Alert details"><Detail f={current} clock={clock} onFinish={() => { setPlaying(false); setSelected(current.id); setClock(ts(current.confirmed_at)); }} /></Card>
          </div>

          <h2 className="mt">Summary of this run</h2>
          <div className="grid g4">
            {result.kpis.map((k) => <Kpi key={k.label} label={k.label} value={k.value} sub={k.sub} />)}
          </div>
          {result.models && (
            <Card title="How good are the models?" sub={`Measured on ${int(result.models.test_blocks)} blocks they never saw, ${int(result.models.test_failed)} of them failed.`}>
              <div className="table-wrap"><table>
                <thead><tr><th>Model</th><th className="num">Accuracy</th><th className="num">Precision</th><th className="num">Recall</th><th className="num">F1</th><th className="num">Caught</th><th className="num">False alarms</th></tr></thead>
                <tbody>{result.models.rows.map((m) => (
                  <tr key={m.name}><td><b>{m.name}</b></td><td className="num">{(m.accuracy * 100).toFixed(2)}%</td><td className="num">{(m.precision * 100).toFixed(1)}%</td>
                    <td className="num">{(m.recall * 100).toFixed(1)}%</td><td className="num">{m.f1.toFixed(3)}</td><td className="num">{int(m.tp)}</td><td className="num">{int(m.fp)}</td></tr>
                ))}</tbody>
              </table></div>
              <p className="small muted mt">Calling every block healthy would score {((1 - result.models.test_failed / result.models.test_blocks) * 100).toFixed(2)}% accuracy, so compare precision and recall. The HDFS labels were made by rules on these logs, so a live system would likely score lower.</p>
            </Card>
          )}
          <div className="row"><button className="btn" onClick={download}>Download findings (JSON)</button><span className="small muted">This file is what the next agents will read.</span></div>
        </>
      )}
    </div>
  );
}
