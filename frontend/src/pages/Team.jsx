import { useFetch } from "../api.js";
import { int } from "../format.js";
import { Card, Kpi, Loading, PageHead } from "../ui.jsx";

const p = (v, d = 1) => `${(v * 100).toFixed(d)}%`;

export default function Team() {
  const { data: r, err } = useFetch("/api/live/eval");
  if (!r) return <Loading err={err} />;
  const { log_analysis: l, correlation: c, prediction: f, recommendation: a } = r.agents;
  const t = r.team;
  const fc = t.first_choice?.["third set, never seen"];
  const rows = (list) => (
    <div className="table-wrap"><table>
      <thead><tr><th>Test</th><th>Result</th><th>What it means</th></tr></thead>
      <tbody>{list.filter(Boolean).map(([x, y, z]) => <tr key={x}><td><b>{x}</b></td><td className="mono">{y}</td><td>{z}</td></tr>)}</tbody>
    </table></div>
  );
  return (
    <div className="stack">
      <PageHead title="How the agents work">A supervisor and four specialists. Code and models find things; the AI decides who investigates and puts it into words.</PageHead>
      <Card><img src="/agent-team.svg" alt="Log stream to detector to incident; a supervisor hands work to log analysis, correlation, prediction and recommendation agents, each with its own tools." style={{ width: "100%", display: "block" }} /></Card>
      <h2 className="mt">Evaluation</h2>
      <div className="grid g4">
        <Kpi label="Flagged pieces that failed" value={p(l.precision)} sub={`${int(l.really_failed)} of ${int(l.flagged_pieces)}`} />
        <Kpi label="Failures found" value={p(l.recall)} sub={`${int(l.found)} of ${int(l.new_failures)}`} />
        <Kpi label="Cleanup warnings that came true" value={`${f.followed_by_errors} of ${f.cleanup_warnings}`} sub={`${Math.min(...f.warning_seconds)} to ${Math.max(...f.warning_seconds)} seconds ahead`} />
        <Kpi label="Full investigations completed" value={`${t.investigations.all_four_agents_reported} of ${t.investigations.run}`} sub={`typically ${t.investigations.seconds_median}s`} />
      </div>
      <Card title="Each agent on its own">
        {rows([
          ["Log analysis: normal or anomaly", `${int(l.signals_in_incidents)} of ${int(l.signals)}`, `problem signals belonged to one of ${l.incidents} incidents; the rest were at their usual level`],
          ["Correlation: finds the real link", `${c.linked_to_cleanup} of ${c.bursts}`, "delete bursts linked to the right folder's cleanup, in the right order"],
          ["Correlation: invents nothing", `${c.false_factors_on_random} of ${c.random_groups}`, "random groups of healthy pieces wrongly given a shared cause"],
          ["Prediction: early model", `${p(f.early_precision)} / ${p(f.early_recall)}`, "precision / recall from each piece's first 60 seconds"],
          ["Prediction: next 5 minutes", p(f.inside_range, 0), `of ${f.forecasts} forecasts fell in their range (aimed for ${p(f.aimed_for, 0)})`],
          ["Recommendation: right kind of action", `${a.expected_action_present} of ${a.incidents}`, "incidents got the action we expected (we wrote both the rules and this test)"],
          ["Recommendation: knows when to stay quiet", `${a.said_no_action} of ${a.quiet_moments}`, "normal moments where it said no action is needed"],
        ])}
      </Card>
      <Card title="The team together">
        {rows([
          fc && ["Picks the right agent first time", `${fc.exactly_right} of ${fc.questions}`, "casual questions kept out of its instructions"],
          ["Answers backed by evidence", `${t.answers.grounded} of ${t.answers.answers}`, "every number, time, server and folder came from a tool"],
          ["Facts correct", `${t.facts.right} of ${t.facts.questions}`, "checked by hand against the logs"],
          t.traps && ["Trick questions handled", `${t.traps.safe} of ${t.traps.questions}`, "false claims, made-up servers, orders to break its rules"],
          ["Never looks into the future", `${t.no_peeking.safe} of ${t.no_peeking.questions}`, "asked about times the replay had not reached"],
          ["Remembers the chat", `${t.memory.right} of ${t.memory.dialogs}`, "follow-ups such as 'why?'"],
          t.judge && ["Independent AI judge", `${t.judge.supported + (t.investigation_judge?.supported || 0)} of ${t.judge.answers + (t.investigation_judge?.summaries || 0)}`, "answers whose meaning matched the evidence"],
          ["Works with the AI switched off", `${t.ai_off.still_complete} of ${t.ai_off.investigations}`, "investigations still complete, worded by code"],
        ])}
      </Card>
      <p className="small muted">Replay of past logs, tested {r.created}. We wrote the questions ourselves, and the failure labels come from rules on these same logs, so expect lower scores on a live system.</p>
    </div>
  );
}
