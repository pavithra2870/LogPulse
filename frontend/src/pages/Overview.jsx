import { useSections } from "../api.js";
import { go } from "../nav.js";
import { compact, dt, int, pct, RUN_LABEL } from "../format.js";
import { Badge, Card, Kpi, Loading, PageHead } from "../ui.jsx";

export default function Overview() {
  const [d, err] = useSections("overview", "insights", "quality", "anomalies");
  if (!d) return <Loading err={err} />;
  const { overview: o, insights, quality, anomalies } = d;
  const passed = quality.checks.filter((c) => c.status === "pass").length;

  return (
    <div className="stack">
      <PageHead eyebrow="LogPulse · OpenStack" title="OpenStack cloud"
        right={<Badge kind={passed === quality.checks.length ? "pass" : "warn"}>{passed}/{quality.checks.length} data checks passed</Badge>}>
        {int(o.total_lines)} log lines from a cloud that creates and deletes virtual machines (VMs). Two normal runs show what healthy looks like; the third had failures injected.
      </PageHead>

      <div className="grid g6">
        <Kpi label="Log lines" value={compact(o.total_lines)} sub={`${o.n_services} services · ${o.n_components} components`} />
        <Kpi label="Event types" value={o.n_templates} sub="99.9% matched to loghub" />
        <Kpi label="VM lifecycles" value={int(o.total_vms)} sub={`${pct(o.lines_with_instance, 0)} of lines`} />
        <Kpi label="Slow VMs flagged" value={anomalies.instances.length} sub={`${anomalies.instances.filter((a) => a.label_strict).length} are confirmed failures`} />
        <Kpi label="Error incidents" value={o.n_incidents} sub={`from ${int((o.levels.ERROR || 0) + (o.levels.CRITICAL || 0))} error lines`} />
        <Kpi label="Labelled failures" value={o.labels.n_strict} sub={`of ${o.labels.n_loose} VMs in failure run`} />
      </div>

      <h2 className="mt">Key findings</h2>
      <div className="grid g2">
        {insights.insights.map((i) => (
          <div key={i.title} className="card insight" onClick={() => go(i.link)}>
            <div className="spread"><span className="title">{i.title}</span><span className="metric">{i.metric}</span></div>
            <div className="detail">{i.detail}</div>
          </div>
        ))}
      </div>

      <Card title="Three log runs" sub="Each file is a separate period. Baselines are learned from the two normal runs only.">
        <div className="table-wrap">
          <table>
            <thead><tr><th>Run</th><th>File</th><th>From</th><th>To</th><th className="num">Hours</th><th className="num">Lines</th><th className="num">Lines / min</th><th className="num">VMs</th><th className="num">Warnings</th><th className="num">Errors</th></tr></thead>
            <tbody>
              {o.runs.map((r) => (
                <tr key={r.source}>
                  <td><span className="row"><span className="swatch dot" style={{ background: r.source === "abnormal" ? "var(--run)" : "var(--normal)" }} />{RUN_LABEL[r.source]}</span></td>
                  <td><code>{r.file}</code></td>
                  <td>{dt(r.start)}</td><td>{dt(r.end)}</td>
                  <td className="num">{r.hours.toFixed(1)}</td>
                  <td className="num">{int(r.lines)}</td>
                  <td className="num">{r.lines_per_min.toFixed(0)}</td>
                  <td className="num">{int(r.vms)}</td>
                  <td className="num">{int(r.levels.WARNING || 0)}</td>
                  <td className="num">{int((r.levels.ERROR || 0) + (r.levels.CRITICAL || 0))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
