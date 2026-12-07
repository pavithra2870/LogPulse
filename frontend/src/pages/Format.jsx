import { Card, PageHead } from "../ui.jsx";

const COLORS = ["var(--brown)", "var(--olive)", "var(--mustard)", "var(--clay)"];

// Real log lines, cut into parts. A part with a name becomes a column.
const DATA = {
  openstack: {
    facts: [["Format", "Plain text, one event per line"], ["Files", "3: two normal runs, one failure run"], ["Time range", "14 to 17 May 2017"], ["Written by", "3 services: API, Compute, Scheduler"]],
    line: [
      ["nova-compute", "Service", "Which part of the cloud wrote it"], [".log.2017-05-14_21:56:26 "],
      ["2017-05-14 21:43:33.901", "Time", "When it happened"], [" "],
      ["2931", "Process", "Which running program"], [" "],
      ["INFO", "Level", "How serious: INFO, WARNING, ERROR or CRITICAL"], [" "],
      ["nova.compute.manager", "Component", "The exact piece of code"], [" ["],
      ["req-5b5b0c22-ccce-41fc-8438-ceb520b5a8c2", "Request ID", "Links lines from the same request"], [" ...] [instance: "],
      ["a445709b-6ad0-40ec-8860-bec60b6ca0c2", "VM ID", "Which virtual machine"], ["] "],
      ["Took 51.59 seconds to build instance.", "Message", "What happened"],
    ],
    added: [["Event type", "VM finished building", "Same message with the numbers removed, so we can count it"], ["Build time", "51.59 seconds", "The number inside the message, so we can measure it"]],
    group: ["25 lines", "1 VM", "All lines with the same VM ID tell that VM's story: created, started, used, deleted."],
    total: "All 207,820 lines parsed. The 51,553 that name a VM became 2,069 VM stories.",
  },
  hdfs: {
    facts: [["Format", "Plain text, one event per line"], ["Files", "1 log file (1.5 GB) and 1 list of failed blocks"], ["Time range", "9 to 11 November 2008"], ["Written by", "203 storage servers and their manager"]],
    line: [
      ["081109", "Date", "Year, month, day: 9 November 2008"], [" "],
      ["203633", "Time", "Hour, minute, second: 20:36:33"], [" "],
      ["147", "Thread", "Which worker inside the program"], [" "],
      ["INFO", "Level", "How serious: INFO or WARN"], [" "],
      ["dfs.DataNode$DataXceiver", "Component", "Which part of HDFS wrote it"], [": writeBlock "],
      ["blk_-3102267849859399193", "Block ID", "Which piece of a file"], [" "],
      ["received exception java.net.SocketTimeoutException", "Message", "What happened"],
    ],
    added: [["Event type", "Write exception", "One of 29 kinds of message"], ["Result", "Failed", "Looked up in the list of failed blocks"]],
    group: ["19 lines", "1 block", "All lines with the same block ID tell that block's story: created, copied 3 times, read, deleted."],
    total: "11,175,629 lines became 575,061 block stories. No line failed to parse.",
  },
};

export default function Format({ dataset }) {
  const D = DATA[dataset];
  let n = 0;
  const parts = D.line.map(([text, name, why]) => (name ? { text, name, why, n: ++n, color: COLORS[(n - 1) % COLORS.length] } : { text }));
  return (
    <div className="stack">
      <PageHead title="Log format">How we turn messy text into clean data.</PageHead>
      <div className="grid g4">{D.facts.map(([k, v]) => <div key={k} className="card kpi"><div className="label">{k}</div><b>{v}</b></div>)}</div>

      <Card title="Step 1. Start with a raw log line">
        <div className="rawline">
          {parts.map((p, i) => (p.name ? <span key={i} style={{ borderBottom: `4px solid ${p.color}` }}>{p.text}<sup style={{ color: p.color }}>{p.n}</sup></span> : <span key={i} className="muted">{p.text}</span>))}
        </div>
      </Card>

      <Card title="Step 2. Split it into columns">
        <div className="table-wrap"><table>
          <thead><tr><th>#</th><th>Column</th><th>Value from this line</th><th>What it means</th></tr></thead>
          <tbody>
            {parts.filter((p) => p.name).map((p) => <tr key={p.n}><td><b style={{ color: p.color }}>{p.n}</b></td><td><b>{p.name}</b></td><td className="mono">{p.text}</td><td>{p.why}</td></tr>)}
            {D.added.map(([k, v, w]) => <tr key={k} style={{ background: "var(--sand)" }}><td><b>+</b></td><td><b>{k}</b> (we add this)</td><td className="mono">{v}</td><td>{w}</td></tr>)}
          </tbody>
        </table></div>
      </Card>

      <Card title="Step 3. Group the lines into a story">
        <div className="row" style={{ gap: 16, fontSize: 17 }}><span className="kpi"><span className="value">about {D.group[0]}</span></span><span aria-hidden="true">→</span><span className="kpi"><span className="value">{D.group[1]}</span></span></div>
        <p className="mt">{D.group[2]}</p>
        <div className="callout mt"><b>{D.total}</b></div>
      </Card>
    </div>
  );
}
