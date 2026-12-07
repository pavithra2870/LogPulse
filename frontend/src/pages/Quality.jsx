import { useSections } from "../api.js";
import { pct } from "../format.js";
import { Badge, Card, Loading, PageHead } from "../ui.jsx";

const ROWS = [
  { key: "baseline_all_normal", label: "Say “normal” for every VM", note: "no model at all" },
  { key: "slow_lifecycle", label: "Slow-step detector (ours)", note: "unsupervised" },
  { key: "unusual_sequence", label: "Unusual-sequence detector", note: "unsupervised" },
];

function EvalTable({ e, title, sub }) {
  return (
    <Card title={title} sub={sub}>
      <div className="table-wrap">
        <table>
          <thead><tr><th>Approach</th><th className="num">Accuracy</th><th className="num">Precision</th><th className="num">Recall</th><th className="num">F1</th><th className="num">Caught</th></tr></thead>
          <tbody>
            {ROWS.map((r) => {
              const s = e[r.key];
              return (
                <tr key={r.key}>
                  <td>{r.label} <span className="faint small">· {r.note}</span></td>
                  <td className="num" style={{ fontWeight: 600 }}>{pct(s.accuracy, 2)}</td>
                  <td className="num">{pct(s.precision, 0)}</td>
                  <td className="num">{pct(s.recall, 0)}</td>
                  <td className="num">{s.f1.toFixed(2)}</td>
                  <td className="num">{s.tp} / {e.positives}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

export default function Quality() {
  const [d, err] = useSections("quality", "evaluation", "overview");
  if (!d) return <Loading err={err} />;
  const { quality, evaluation: ev, overview: o } = d;
  const pass = quality.checks.filter((c) => c.status === "pass").length;
  const strict = new Set(o.labels.strict);

  return (
    <div className="stack">
      <PageHead eyebrow="Trust the data" title="Data quality & labels"
        right={<Badge kind={pass === quality.checks.length ? "pass" : "warn"}>{pass}/{quality.checks.length} checks passed</Badge>}>
        Before anyone trains on this data: every line accounted for, parser verified against loghub's reference, and an honest look at the labels.
      </PageHead>

      <Card title="Validation checks" sub="Run automatically at the end of the pipeline (backend/data/validate.py)">
        <div className="table-wrap">
          <table>
            <thead><tr><th></th><th>Check</th><th>Expected</th><th>Got</th><th>Why it matters</th></tr></thead>
            <tbody>
              {quality.checks.map((c) => (
                <tr key={c.check}>
                  <td><Badge kind={c.status}>{c.status}</Badge></td>
                  <td style={{ fontWeight: 500 }}>{c.check}</td>
                  <td className="small">{c.expected}</td>
                  <td className="small mono">{c.actual}</td>
                  <td className="small muted">{c.why}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <div className="grid g2">
        <Card title={`Only ${o.labels.n_strict} of ${o.labels.n_loose} “abnormal” VMs actually failed`}
          sub="Each square is one VM from the failure-injection run. Red = named in anomaly_labels.txt.">
          <div className="waffle">
            {Array.from({ length: o.labels.n_loose }, (_, i) => <i key={i} className={i < strict.size ? "on" : ""} />)}
          </div>
          <div className="legend mt">
            <span><i className="swatch" style={{ background: "var(--fault)" }} />Injected failure ({o.labels.n_strict})</span>
            <span><i className="swatch" style={{ background: "var(--normal)", opacity: 0.45 }} />Ran during failure run, behaves normally ({o.labels.n_loose - o.labels.n_strict})</span>
          </div>
          <div className="callout mt">
            Common benchmarks (e.g. the AIT split) label <b>all {o.labels.n_loose}</b> VMs as anomalous. Our timing analysis shows {o.labels.n_loose - o.labels.n_strict - 1} of them are
            indistinguishable from normal VMs — that is label noise, and it caps any model trained on it.
          </div>
        </Card>

        <Card title="The accuracy trap" sub="Why 95% accuracy can mean nothing on this data">
          <div className="grid g2">
            <div>
              <div className="faint small">“All normal” accuracy, {o.labels.n_loose}-VM labels</div>
              <div style={{ fontSize: 30, fontWeight: 700 }}>{pct(ev.label_loose.baseline_all_normal.accuracy)}</div>
            </div>
            <div>
              <div className="faint small">“All normal” accuracy, {o.labels.n_strict}-VM labels</div>
              <div style={{ fontSize: 30, fontWeight: 700 }}>{pct(ev.label_strict.baseline_all_normal.accuracy)}</div>
            </div>
          </div>
          <p className="muted mt">
            A model that never detects anything already scores 90–99.8% accuracy. Judge detectors by <b>recall</b> (failures caught) and
            <b> precision</b> (alarms that were real), on the {o.labels.n_strict} confirmed failures.
          </p>
        </Card>
      </div>

      <div className="grid g2">
        <EvalTable e={ev.label_strict} title={`Against the ${o.labels.n_strict} confirmed failures`} sub="The labels we trust" />
        <EvalTable e={ev.label_loose} title={`Against all ${o.labels.n_loose} failure-run VMs`} sub="Noisy benchmark labels — low recall here is expected" />
      </div>
    </div>
  );
}
