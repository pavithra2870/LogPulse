import { useState } from "react";
import { useSections } from "../api.js";
import { StripPlot } from "../charts.jsx";
import { dt, RUN_LABEL, sec, shortId } from "../format.js";
import { Badge, Card, Loading, PageHead } from "../ui.jsx";
import VmEvidence from "../VmEvidence.jsx";

function explain(e) {
  if (e.driver === "traffic_drop")
    return ["The cloud went silent", `Requests fell from ${e.api_per_min_before.toFixed(0)} to ${e.api_per_min_during.toFixed(1)} a minute for ${(e.minutes / 60).toFixed(1)} hours. No error reported it.`];
  const login = e.top_templates.some((t) => t.template.includes("validate token"));
  if (login) return ["Login service failed", e.driver === "api_p95" ? "Users could not be verified, and requests became slow." : "Users could not be verified."];
  return ["Slow requests", "Requests were slower than usual for one minute, with no errors."];
}

export default function Anomalies() {
  const [d, err] = useSections("anomalies", "sessions", "incidents");
  const [vm, setVm] = useState(null);
  if (!d) return <Loading err={err} />;
  const rows = d.sessions.rows.filter((r) => r.image_to_boot != null);
  const time = Object.fromEntries(rows.map((r) => [r.instance_id, r.image_to_boot]));
  const pt = (r) => ({ id: r.instance_id, v: r.image_to_boot, hot: r.flag_slow, label: `VM ${shortId(r.instance_id)}` });
  const normal = rows.filter((r) => r.source !== "abnormal");
  const groups = [
    { name: "Normal runs", color: "var(--normal)", points: normal.map(pt) },
    { name: "Failure run", color: "var(--run)", points: rows.filter((r) => r.source === "abnormal").map(pt) },
  ];
  const v = normal.map((r) => r.image_to_boot).sort((a, b) => a - b);
  const flagged = d.anomalies.instances;
  const selected = vm || flagged[0]?.instance_id;
  const max = v[v.length - 1];

  return (
    <div className="stack">
      <PageHead title="Early anomalies">We learn what normal looks like, then flag what is far from it.</PageHead>

      <Card title="Which VMs are too slow to start?">
        <p className="answer">Almost every VM starts in about 13 seconds. These {flagged.length} red ones took much longer.</p>
        <StripPlot groups={groups} band={[v[Math.floor(v.length * 0.01)], max]} xLabel="seconds from creating the disk image to the VM starting" onPick={(p) => setVm(p.id)} fmt={(x) => `${+x.toFixed(1)}s`} />
        <p className="small muted">Each dot is one VM. The shaded strip is the normal range. Click a dot to read its logs.</p>
      </Card>

      <div className="grid g2">
        <Card title={`The ${flagged.length} slow VMs`}>
          <p className="answer">{flagged.filter((a) => a.label_strict).length} are confirmed failures. Normal is 13 seconds, and never above {sec(max)}.</p>
          <table>
            <thead><tr><th>VM</th><th className="num">Time taken</th><th>Really failed?</th></tr></thead>
            <tbody>{flagged.map((a) => (
              <tr key={a.instance_id} className={`clickable ${selected === a.instance_id ? "selected" : ""}`} onClick={() => setVm(a.instance_id)}>
                <td className="mono">{shortId(a.instance_id)}</td><td className="num">{sec(time[a.instance_id])}</td>
                <td>{a.label_strict ? <Badge kind="fail">Yes</Badge> : <Badge kind="neutral">Not labelled</Badge>}</td>
              </tr>))}</tbody>
          </table>
        </Card>
        <Card title="Proof from the logs">
          <p className="answer">Look for the long gap. That is where the VM got stuck.</p>
          <VmEvidence id={selected} />
        </Card>
      </div>

      <Card title="Other unusual moments">
        <table>
          <thead><tr><th>When</th><th>What happened</th><th>Details</th></tr></thead>
          <tbody>{d.anomalies.episodes.map((e) => { const [a, b] = explain(e); return <tr key={e.id}><td style={{ whiteSpace: "nowrap" }}>{dt(e.start)}</td><td><b>{a}</b></td><td>{b}</td></tr>; })}</tbody>
        </table>
        <details className="mt"><summary>See all {d.incidents.incidents.length} error incidents</summary>
          <table className="mt"><thead><tr><th>When</th><th>Run</th><th>Error message</th></tr></thead>
            <tbody>{d.incidents.incidents.map((i) => <tr key={i.incident_id}><td style={{ whiteSpace: "nowrap" }}>{dt(i.timestamp)}</td><td>{RUN_LABEL[i.source]}</td><td className="tpl">{i.headline}</td></tr>)}</tbody></table>
        </details>
      </Card>
    </div>
  );
}
