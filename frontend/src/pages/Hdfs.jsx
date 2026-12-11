import { useEffect, useState } from "react";
import { useFetch } from "../api.js";
import { BarList } from "../charts.jsx";
import { compact, dt, int, pct } from "../format.js";
import { go } from "../nav.js";
import { Badge, Card, Kpi, Loading, PageHead, Seg } from "../ui.jsx";

const useH = (name) => useFetch(`/api/hdfs/section/${name}`);

/* ---------------- Overview ---------------- */
export function HOverview() {
  const { data: o, err } = useH("overview");
  const { data: ins } = useH("insights");
  const { data: q } = useH("quality");
  const { data: f } = useH("failures");
  if (!o || !ins || !q || !f) return <Loading err={err} />;
  const pass = q.checks.filter((c) => c.status === "pass").length;
  const best = f.detectors[f.detectors.length - 1];
  return (
    <div className="stack">
      <PageHead title="HDFS storage cluster" right={<Badge kind={pass === q.checks.length ? "pass" : "warn"}>{pass}/{q.checks.length} data checks passed</Badge>}>
        {int(o.lines)} log lines over {o.hours.toFixed(1)} hours. HDFS splits files into blocks and keeps 3 copies of each on different servers (DataNodes).
        We follow every block and find the ones that failed.
      </PageHead>
      <div className="grid g4">
        <Kpi label="Log lines" value={`${(o.lines / 1e6).toFixed(1)}M`} sub={`${dt(o.start)} to ${dt(o.end)}`} />
        <Kpi label="Blocks tracked" value={int(o.blocks)} sub={`across ${o.nodes} DataNodes`} />
        <Kpi label="Failed blocks" value={int(o.failed)} sub={`${pct(o.failed / o.blocks)} of all blocks`} />
        <Kpi label="Caught in test half" value={pct(best.recall, 0)} sub={`${pct(best.precision, 0)} of alarms were real`} />
      </div>
      <h2 className="mt">Key findings</h2>
      <div className="grid g2">
        {ins.insights.map((i) => (
          <div key={i.title} className="card insight" onClick={() => go(i.page)}>
            <div className="spread"><span className="title">{i.title}</span><span className="metric">{i.metric}</span></div>
            <div className="detail">{i.detail}</div>
          </div>
        ))}
      </div>
      <div className="grid g2">
        <Card title="How blocks fail" sub="Failed blocks by pattern">
          <BarList items={f.modes.filter((m) => m.failed).sort((a, b) => b.failed - a.failed).map((m) => ({ label: m.name, value: m.failed }))} fmt={int} color="var(--clay)" />
        </Card>
        <Card title="Where the logs come from" sub="Lines per HDFS component">
          <BarList items={o.components.slice(0, 6).map((c) => ({ label: c.name.replace("dfs.", ""), value: c.lines }))} fmt={compact} />
        </Card>
      </div>
    </div>
  );
}

/* ---------------- Failures ---------------- */
function BlockLines({ block }) {
  const { data, err } = useFetch(`/api/hdfs/logs?block=${encodeURIComponent(block)}&limit=100`);
  if (err) return <div className="callout crit">Could not load this block: {err}</div>;
  if (!data) return <div className="empty">Loading log lines…</div>;
  return (
    <div className="loglines" style={{ maxHeight: 380 }}>
      {data.rows.map((l, i) => (
        <div key={i} className="logline" style={{ gridTemplateColumns: "70px 46px 36px 1fr" }}>
          <span className="ts">{l.timestamp.slice(11, 19)}</span><span className={`lvl lvl-${l.level}`}>{l.level}</span><span className="faint">{l.event}</span><span>{l.message}</span>
        </div>))}
    </div>
  );
}
function Groups({ g }) {
  const max = Math.max(...g.groups.map((x) => x.blocks));
  return (
    <Card title={`Kinds of failure found by clustering: ${g.k}`} sub={`k-means grouped the failed blocks by which messages they logged. It saw no labels and none of our ${g.n_rules} patterns.`}>
      <div className="table-wrap" style={{ maxHeight: 440 }}><table>
        <thead><tr><th>What sets the group apart</th><th className="num">Failed blocks</th><th style={{ width: "18%" }} /><th>Our pattern for it</th></tr></thead>
        <tbody>{g.groups.map((x, i) => (
          <tr key={i}><td>{x.events.length ? x.events.join(" + ") : <span className="muted">{x.rule_share < 0.9 ? "Mixed: no single message in common" : "No unusual message: something expected is missing"}</span>}</td>
            <td className="num">{int(x.blocks)}</td>
            <td><div className="bar-track"><div className="bar-fill" style={{ width: `${(x.blocks / max) * 100}%`, background: "var(--brown)" }} /></div></td>
            <td>{x.rule}{x.rule_share < 0.9 && <span className="small muted"> ({pct(x.rule_share, 0)} of the group)</span>}</td></tr>))}
        </tbody>
      </table></div>
      <p className="small muted mt">Agreement with loghub's own failure types (1.00 means identical): clustering {g.match_clusters.toFixed(2)}, our patterns {g.match_rules.toFixed(2)}. So the patterns stay in charge. Clustering shows where one pattern hides several kinds. The number of groups is capped at {g.k}.</p>
    </Card>
  );
}
export function HAnomalies() {
  const { data: f, err } = useH("failures");
  const { data: c } = useH("clusters");
  const [mode, setMode] = useState("write_exception");
  const [blk, setBlk] = useState(null);
  if (!f) return <Loading err={err} />;
  const modes = f.modes.filter((m) => m.failed);
  const M = modes.find((m) => m.key === mode);
  const block = blk || M.examples[0];
  const w = f.lead.healthy_write;
  return (
    <div className="stack">
      <PageHead title="Failures and early signals">What goes wrong with blocks, how well simple rules catch it, and the log lines that prove it.</PageHead>
      <Card title="How well simple rules catch failures" sub={`Learned on the first half of blocks, scored on the other ${int(f.test_blocks)} (${int(f.test_failed)} failures)`}>
        <div className="table-wrap"><table>
          <thead><tr><th>Rule</th><th className="num">Failures caught</th><th className="num">Recall</th><th className="num">Precision</th><th className="num">F1</th><th className="num">Accuracy</th></tr></thead>
          <tbody>{f.detectors.map((d) => (
            <tr key={d.key}><td><b>{d.name}</b><div className="small muted">{d.how}</div></td><td className="num">{int(d.tp)}</td><td className="num">{pct(d.recall)}</td>
              <td className="num">{d.tp + d.fp ? pct(d.precision) : "–"}</td><td className="num">{d.f1.toFixed(2)}</td><td className="num">{pct(d.accuracy)}</td></tr>))}</tbody>
        </table></div>
        <p className="small muted mt">Doing nothing already scores {pct(f.detectors[0].accuracy)} accuracy, so compare recall and precision. loghub's labels were themselves written as rules over these logs, so high scores here are easier to get than on a live system.</p>
      </Card>
      <div className="grid g2">
        <Card title="Early signal: the copies clock" sub="Time for a healthy block to confirm all 3 copies">
          <div className="grid g3">
            {[["Typical", w.p50], ["99% within", w.p99], ["99.9% within", w.p999]].map(([l, v]) => (
              <div key={l} className="kpi"><div className="label">{l}</div><div className="value">{int(v)}s</div></div>))}
          </div>
          <p className="mt">If a block has not confirmed 3 copies after {int(w.p999)} seconds, raise an alert. {int(f.lead.n_incomplete)} failed blocks never confirmed 3 copies.</p>
        </Card>
        <Card title="What to do about each pattern" sub="Select a pattern to see its evidence below">
          <div className="row">{modes.map((m) => <button key={m.key} className={`chip ${m.key === mode ? "on" : ""}`} onClick={() => { setMode(m.key); setBlk(null); }}>{m.name} · {int(m.failed)}</button>)}</div>
          <p className="mt"><b>{M.name}.</b> {M.why}</p>
          <p className="mt"><b>Next check:</b> {M.action}</p>
          <p className="small muted mt">{int(M.failed)} failed blocks and {int(M.healthy)} healthy blocks show this pattern, so {pct(M.risk)} of matches are real failures.</p>
        </Card>
      </div>
      {c && <Groups g={c.failures} />}
      <Card title={`Evidence: ${M.name.toLowerCase()}`} sub="Every log line of one failed block, in order">
        <div className="row" style={{ marginBottom: 10 }}>{M.examples.map((b) => <button key={b} className={`chip ${b === block ? "on" : ""}`} onClick={() => setBlk(b)}>{b}</button>)}</div>
        <BlockLines block={block} />
      </Card>
    </div>
  );
}

/* ---------------- DataNodes ---------------- */
export function HNodes() {
  const { data: n, err } = useH("nodes");
  if (!n) return <Loading err={err} />;
  const hot = n.nodes.filter((x) => x.rate > 3 * n.overall);
  return (
    <div className="stack">
      <PageHead title="DataNodes">Which storage servers are involved in failures most often.</PageHead>
      <Card title={`${hot.length} servers stand out`} sub={`Share of each server's block writes that belong to a failed block. Average: ${pct(n.overall)}. Top 20 of ${n.nodes.length}.`}>
        <BarList items={n.nodes.slice(0, 20).map((x) => ({ label: x.node, value: x.rate, title: `${int(x.failed)} of ${int(x.writes)} writes`, color: x.rate > 3 * n.overall ? "var(--clay)" : "var(--normal)" }))} fmt={(v) => pct(v)} />
        <div className="legend mt"><span><i className="swatch" style={{ background: "var(--clay)" }} />More than 3× the average</span><span><i className="swatch" style={{ background: "var(--normal)" }} />Closer to average</span></div>
        <div className="callout mt">Check these servers first: {hot.map((x) => x.node).join(", ")}. Each block is written to 3 servers, so being involved in a failure does not prove a server caused it.</div>
      </Card>
      <Card title="All servers">
        <div className="table-wrap" style={{ maxHeight: 420 }}><table>
          <thead><tr><th>DataNode</th><th className="num">Block writes</th><th className="num">Of failed blocks</th><th className="num">Share</th></tr></thead>
          <tbody>{n.nodes.map((x) => <tr key={x.node}><td className="mono">{x.node}</td><td className="num">{int(x.writes)}</td><td className="num">{int(x.failed)}</td><td className="num">{pct(x.rate)}</td></tr>)}</tbody>
        </table></div>
      </Card>
    </div>
  );
}

/* ---------------- Quality ---------------- */
export function HQuality() {
  const { data: q, err } = useH("quality");
  if (!q) return <Loading err={err} />;
  return (
    <div className="stack">
      <PageHead title="Data quality">Checks on the full HDFS dataset, run at the end of the pipeline.</PageHead>
      <Card><div className="table-wrap"><table>
        <thead><tr><th>Result</th><th>Check</th><th>Expected</th><th>Got</th><th>Why it matters</th></tr></thead>
        <tbody>{q.checks.map((c) => <tr key={c.check}><td><Badge kind={c.status}>{c.status}</Badge></td><td><b>{c.check}</b></td><td className="mono small">{c.expected}</td><td className="mono small">{c.actual}</td><td className="small muted">{c.why}</td></tr>)}</tbody>
      </table></div></Card>
    </div>
  );
}

/* ---------------- Log explorer ---------------- */
const PAGE = 100;
export function HLogs({ arg }) {
  const [level, setLevel] = useState("");
  const [scope, setScope] = useState("");
  const [event, setEvent] = useState(arg || "");
  const [draft, setDraft] = useState("");
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  useEffect(() => setEvent(arg || ""), [arg]);
  useEffect(() => { const t = setTimeout(() => setQ(draft), 350); return () => clearTimeout(t); }, [draft]);
  useEffect(() => setOffset(0), [level, scope, event, q]);
  const p = new URLSearchParams({ limit: PAGE, offset });
  if (level) p.set("level", level);
  if (scope) p.set("failed", scope);
  if (event) p.set("event", event);
  if (q) p.set("q", q);
  const { data, err } = useFetch(`/api/hdfs/logs?${p}`);
  return (
    <div className="stack">
      <PageHead title="Log explorer">Every line from every failed block, plus a 1% sample of the rest. Search by block ID, IP address or text.</PageHead>
      <Card>
        <div className="row" style={{ marginBottom: 12 }}>
          <Seg value={scope} onChange={setScope} options={[{ value: "", label: "All" }, { value: "true", label: "Failed blocks" }, { value: "false", label: "Others" }]} />
          <Seg value={level} onChange={setLevel} options={[{ value: "", label: "All levels" }, { value: "WARN", label: "Warnings" }]} />
          <input type="search" aria-label="Search" placeholder="Search block, IP or text" value={draft} onChange={(e) => setDraft(e.target.value)} />
          {event && <button className="btn" onClick={() => setEvent("")}>Event {event} ✕</button>}
          {data && <span className="small muted">{int(data.total)} lines</span>}
        </div>
        {err && <div className="callout crit">Could not load logs: {err}</div>}
        <div className="table-wrap" style={{ maxHeight: 620 }}><table>
          <thead><tr><th>Time</th><th>Level</th><th>Event</th><th>Block</th><th>Message</th></tr></thead>
          <tbody>{data?.rows.map((r, i) => <tr key={i}><td className="mono small" style={{ whiteSpace: "nowrap" }}>{r.timestamp.slice(5, 19)}</td><td><span className={`lvl lvl-${r.level}`}>{r.level}</span></td><td><code>{r.event}</code></td><td>{r.failed ? <Badge kind="fail">failed</Badge> : <span className="small muted">sample</span>}</td><td className="tpl">{r.message}</td></tr>)}</tbody>
        </table></div>
        {data?.total > PAGE && <div className="row mt"><button className="btn" disabled={!offset} onClick={() => setOffset(offset - PAGE)}>Previous</button><button className="btn" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Next</button><span className="small muted">{int(offset + 1)}–{int(Math.min(offset + PAGE, data.total))}</span></div>}
      </Card>
    </div>
  );
}
