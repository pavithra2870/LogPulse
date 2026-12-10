import { useFetch } from "../api.js";
import { int } from "../format.js";
import { Badge, Card, Loading, PageHead } from "../ui.jsx";

const pct = (v) => `${(v * 100).toFixed(1)}%`;
const f1 = (v) => (v * 100).toFixed(1);

/* A table whose last column is a bar from zero. rows: [name, ...cells, value, note] */
function Compare({ head, rows, max = 1 }) {
  return (
    <div className="table-wrap"><table>
      <thead><tr>{head.map((h) => <th key={h}>{h}</th>)}</tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.name}>
          <td><b>{r.name}</b> {r.used && <Badge kind="good">in use</Badge>}</td>
          {r.cells.map((c, i) => <td key={i} className="mono">{c}</td>)}
          <td style={{ minWidth: 180 }} title={`${r.name}: ${r.label}`}>
            <span className="lab-bar"><span className="bar-track"><span className="bar-fill" style={{ display: "block", width: `${(r.value / max) * 100}%` }} /></span><span className="mono">{r.label}</span></span>
          </td>
        </tr>
      ))}</tbody>
    </table></div>
  );
}

const score = (name, m, used) => m && { name, used, cells: [pct(m.precision), pct(m.recall), int(m.fp)], value: m.f1, label: f1(m.f1) };
const runs = (m) => (m?.f1_runs ? `${f1(Math.min(...m.f1_runs))} to ${f1(Math.max(...m.f1_runs))}` : "one run");
const whole = (name, m, used) => m && { name, used, cells: [runs(m)], value: m.f1, label: f1(m.f1) };

export default function Lab() {
  const { data: d, err } = useFetch("/api/models");
  if (!d) return <Loading err={err} />;
  const { models: base, lstm: l, transformer: t, context: c, cleanup: cu, forecast: f, changepoint: cp } = d;
  const need = (x, run, body) => (x ? body() : <p className="muted">No results yet. Run <code>python -m backend.models.{run}</code></p>);
  const forecasters = [["no change", "Guess “no change”"], ["today", "Similar past moments"], ["Hawkes", "Hawkes style"], ["Chronos", "Chronos (pretrained)"], ["CatBoost", "CatBoost on recent counts"]];
  const maxError = f ? Math.max(...forecasters.map(([k]) => f.methods[k].replay.typical_error)) : 1;

  return (
    <div className="stack">
      <PageHead title="Model lab">Which models we tried on the HDFS logs, how they compare, and which ones made it into the product. Every bar starts at zero.</PageHead>

      <Card title="Will a new piece fail? Judged after 60 seconds" sub={`${int(base.test_blocks)} unseen pieces, ${int(base.test_failed)} of them failed. Higher F1 is better.`}>
        <Compare head={["Model", "Precision", "Recall", "False alarms", "F1"]} rows={[
          score("CatBoost", base.early, true), score("LSTM classifier", l?.classifier_early), score("Transformer classifier", t?.classifier_early),
          score("LSTM next event (healthy only)", l?.next_event_early), score("Transformer masked (healthy only)", t?.masked_early),
          score("CatBoost + surroundings", c?.block_and_context)].filter(Boolean)} />
        <p className="small muted mt">Very different models land on the same score: the first 60 seconds do not hold more than this.
          {c && ` Of the ${c.missed_by_block_only} failures the in-use model misses, ${c.of_those_later_log.delete_error} only show up later, when the piece is deleted.`}</p>
      </Card>

      <Card title="Did a piece fail? Judged on its whole story" sub="Same pieces. Neural models were trained 3 times; the bar is the middle run.">
        <Compare head={["Model", "Range over 3 runs", "F1"]} rows={[
          whole("CatBoost", base.catboost), whole("LSTM classifier", l?.classifier_full), whole("Transformer classifier", t?.classifier_full),
          whole("LSTM next event (healthy only)", l?.next_event_full), whole("Isolation Forest (healthy only)", base.isolation_forest)].filter(Boolean)} />
      </Card>

      <Card title="How many problems in the next 5 minutes?" sub={f ? `${f.points.replay} forecasts on the replay. Lower error is better.` : ""}>
        {need(f, "forecast", () => (
          <>
            <Compare max={maxError} head={["Method", "9 in 10 range: held", "Range width", "Typical error"]} rows={forecasters.map(([k, name]) => {
              const r = f.methods[k].replay;
              return { name, used: k === "CatBoost", cells: [pct(r.range_90.inside), r.range_90.width], value: r.typical_error, label: r.typical_error.toFixed(1) };
            })} />
            <p className="small muted mt">Ranges come from conformal prediction: sized from each method's own errors on older logs.</p>
          </>
        ))}
      </Card>

      <Card title="Which pieces will fail when a folder is cleaned up?" sub="Tried and dropped: the model did worse than a one-line rule.">
        {need(cu, "cleanup", () => <Compare head={["Method", "Precision", "Recall", "False alarms", "F1"]} rows={[score("Rule: copied more than 3 times", cu["rule: copied more than 3 times"]), score("CatBoost with all the facts", cu.model)]} />)}
      </Card>

      <Card title="Can we warn before the alert level is crossed?" sub="Change-point detection (CUSUM). Partly: not added to the live system.">
        {need(cp, "changepoint", () => (
          <>
            <div className="table-wrap"><table>
              <thead><tr><th>Problem</th><th>Became unusual</th><th>Warned earlier</th><th>Flags raised</th><th>Flags that led to nothing</th></tr></thead>
              <tbody>{Object.entries(cp.kinds).filter(([, k]) => k.flags || k.unusual_times).map(([id, k]) => (
                <tr key={id}><td><b>{k.title}</b></td><td className="mono">{k.unusual_times}</td><td className="mono">{k.warned_earlier}</td><td className="mono">{k.flags}</td><td className="mono">{k.flags_with_nothing_after}</td></tr>
              ))}</tbody>
            </table></div>
            <p className="small muted mt">{cp.total.earlier} of {cp.total.onsets} caught early{cp.total.median_lead_seconds ? `, typically ${cp.total.median_lead_seconds} seconds ahead` : ""}; {cp.total.flags_with_nothing_after ?? cp.total.useless} of {cp.total.flags} flags led to nothing.</p>
          </>
        ))}
      </Card>

      <p className="small muted">All tests use one cluster's logs, and the failure labels come from rules on those same logs. Expect lower scores on another system.</p>
    </div>
  );
}
