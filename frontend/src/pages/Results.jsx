import { useFetch } from "../api.js";
import { int } from "../format.js";
import { Card, Kpi, Loading, PageHead } from "../ui.jsx";

const p = (v, d = 1) => `${(v * 100).toFixed(d)}%`;

function Table({ head, rows, text }) {
  return (
    <div className="table-wrap">
      <table>
        <thead><tr>{head.map((h, i) => <th key={h} className={i && !text ? "num" : ""}>{h}</th>)}</tr></thead>
        <tbody>{rows.map((r) => <tr key={r[0]}>{r.map((c, i) => <td key={i} className={i && !text ? "num" : ""}>{c}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

function OpenStack({ o }) {
  const d = o.detection, w = o.warning_seconds_before_vm_ready;
  return (
    <>
      <div className="grid g4">
        <Kpi label="Failures caught" value={`${d.tp} of ${d.tp + d.fn}`} sub={`recall ${p(d.recall, 0)}`} />
        <Kpi label="VM alerts that were right" value={p(d.precision, 0)} sub={`${d.tp} of ${d.tp + d.fp} · F1 ${d.f1.toFixed(2)}`} />
        <Kpi label="Typical early warning" value={`${w.median}s`} sub={`${w.min}s to ${w.max}s before the VM was ready`} />
        <Kpi label="False VM alarms" value={o.held_out_normal.false_alarms} sub={`on ${int(o.held_out_normal.vms)} unseen normal VMs`} />
      </div>
      <Card title="What the agent did on each run" sub="Normal runs have no injected failures and no labels for system problems, so those alerts are not scored.">
        <Table head={["Run", "Log lines", "VMs", "Alerts", "VMs flagged", "Set aside", "Seconds"]}
          rows={Object.values(o.runs).map((r) => [r.name, int(r.lines), int(r.vms), r.alerts, r.vms_flagged, r.set_aside, r.seconds_without_ai])} />
      </Card>
    </>
  );
}

function Hdfs({ h }) {
  const d = h.detection, e = h.early;
  const models = [[`Early model: first ${e.seconds_after_creation}s`, h.models.early], ["Full model: whole history", h.models.catboost], ["Isolation Forest: no labels", h.models.isolation_forest]];
  return (
    <>
      <div className="grid g4">
        <Kpi label="Failed blocks in alerts" value={p(d.recall)} sub={`${int(d.tp)} of ${int(d.tp + d.fn)}`} />
        <Kpi label="Alerted blocks that failed" value={p(d.precision)} sub={`F1 ${d.f1.toFixed(3)}`} />
        <Kpi label="Alerts raised" value={h.alerts} sub={`from ${int(h.lines)} log lines`} />
        <Kpi label="Warned before any rule" value={int(e.warned_before_any_rule)} sub={`failed blocks, ${e.seconds_ahead_of_rules.median}s or more ahead`} />
      </div>
      <Card title="Results by alert type">
        <Table head={["Alert", "Alerts", "Blocks", "Really failed", "Precision"]} rows={h.by_type.map((t) => [t.title, t.alerts, int(t.blocks), int(t.failed), p(t.precision)])} />
      </Card>
      <Card title="Models, on blocks they never saw">
        <Table head={["Model", "Precision", "Recall", "F1", "Caught", "False alarms"]} rows={models.map(([n, m]) => [n, p(m.precision), p(m.recall), m.f1.toFixed(3), int(m.tp), int(m.fp)])} />
      </Card>
    </>
  );
}

export default function Results({ dataset }) {
  const { data: r, err } = useFetch("/api/agent/eval");
  if (!r) return <Loading err={err} />;
  const w = r.explanations, j = r.judge;
  const h = r.hdfs, o = r.openstack;
  const repeat = Object.values(o.runs).every((x) => x.same_answer_twice) && h.same_answer_twice;
  const verified = Object.values(o.runs).reduce((a, x) => a + x.evidence_verified, h.evidence_verified);
  const alerts = Object.values(o.runs).reduce((a, x) => a + x.alerts, h.alerts);
  return (
    <div className="stack">
      <PageHead title={`Agent results · ${dataset === "hdfs" ? "HDFS" : "OpenStack"}`}>How the log analysis agent works, and how well it did when evaluated.</PageHead>
      <Card title="The agent pipeline"><img src="/agent-pipeline.svg" alt="Load, two parallel checks, decide, explain, verify, alerts: for OpenStack and HDFS." style={{ width: "100%", display: "block" }} /></Card>
      <h2 className="mt">1 · Does it find the failures, and early?</h2>
      {dataset === "hdfs" ? <Hdfs h={h} /> : <OpenStack o={o} />}
      <h2 className="mt">2 · Can we trust the explanations? <span className="small muted">(both datasets)</span></h2>
      <div className="grid g4">
        <Kpi label="Backed by real log lines" value={`${verified} of ${alerts}`} sub="alerts checked against the logs" />
        <Kpi label="Passed the number check" value={`${w.by_ai} of ${w.written}`} sub={`${w.rejected_by_number_check} rejected, ${w.failed_calls_fell_back} failed calls`} />
        <Kpi label="Judge: grounded" value={`${j.grounded} / 5`} sub={`${j.grounded_4_or_more} of ${j.scored} scored 4 or 5`} />
        <Kpi label="Judge: useful · clear" value={`${j.useful} · ${j.clear}`} sub="out of 5" />
      </div>
      <Card title="What the judge marked down" sub={`Judge: ${j.model}. Writer: ${w.writer_model}. An AI grading an AI is a guide, not proof.`}>
        <Table text head={["Alert", "Problem found"]} rows={j.weakest.map((x, i) => [`${i + 1}. ${x.alert}`, x.problem])} />
      </Card>
      <h2 className="mt">3 · Is it reliable and fast?</h2>
      <div className="grid g3">
        <Kpi label="Same alerts on a second run" value={repeat ? "Yes" : "No"} sub="detection is deterministic" />
        <Kpi label="Detection time" value={`${dataset === "hdfs" ? h.seconds_without_ai : o.runs.abnormal.seconds_without_ai}s`} sub="one run, without AI" />
        <Kpi label="AI writing time" value={`${w.seconds_total}s`} sub={`${w.written} explanations`} />
      </div>
      <p className="small muted">Evaluated {r.created}. Replays of past logs, not a live system. HDFS labels were made by rules on these logs, so a live system would likely score lower.</p>
    </div>
  );
}
