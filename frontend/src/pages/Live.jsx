import { useEffect, useRef, useState } from "react";
import { int } from "../format.js";
import { Badge, Seg } from "../ui.jsx";
import EvidenceGraph from "../EvidenceGraph.jsx";

const SPEEDS = [{ value: 10, label: "10x" }, { value: 30, label: "30x" }, { value: 60, label: "60x" }, { value: 120, label: "120x" }];
const ORDER = ["log_analysis", "correlation", "prediction", "recommendation"];
const AGENT = {
  supervisor: ["Supervisor", ""], log_analysis: ["Log analysis", "What happened?"], correlation: ["Correlation", "What is connected?"],
  prediction: ["Prediction", "What is next?"], recommendation: ["Recommendation", "What should we do?"],
};
const TOOL = (t) => t.replaceAll("_", " ");
const LABEL = { anomaly: ["fail", "Anomaly"], warning: ["warn", "Early warning"] };
const Risk = ({ i }) => <Badge kind={i.severity}>{i.severity[0].toUpperCase() + i.severity.slice(1)} {i.label === "warning" ? "risk" : "severity"}</Badge>;
const SUGGEST = ["What is going on right now?", "Is this normal or an anomaly?", "What is it connected to?", "What will happen next?", "What should I do first?"];

async function post(path, body = {}) {
  const r = await fetch(`/api/live${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Something went wrong");
  return data;
}

/* ---------------- cards: what an agent's tool found ---------------- */
function Found({ card, incident, onDecide }) {
  if (card.type === "note") return <p className="muted">{card.text}</p>;
  const stats = (items) => <div className="stats">{items.map(([k, v]) => <div key={k}><span>{k}</span><b>{v}</b></div>)}</div>;
  return (
    <div className="found">
      <div className="found-title">{card.title}</div>
      {card.lasts && card.lasts !== "unknown" && <div className="small muted">Expected recovery time: similar problems lasted {card.lasts}.</div>}
      {card.stats && stats(card.stats)}
      {card.type === "stats" && stats(card.items)}
      {card.type === "table" && (
        <div className="table-wrap"><table>
          <thead><tr>{card.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>{card.rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{c === "anomaly" ? <Badge kind="fail">anomaly</Badge> : c === "normal" || c === "kept" ? <Badge kind="good">{c}</Badge> : String(c).startsWith("rejected:") ? <Badge kind="neutral">{c}</Badge> : c}</td>)}</tr>)}</tbody>
        </table></div>
      )}
      {card.type === "timeline" && <ol className="tl">{card.items.map((x, i) => <li key={i} className={x.bad ? "bad" : ""}><span className="mono">{x.time}</span><span>{x.text}</span></li>)}</ol>}
      {card.type === "logs" && <div className="loglines" style={{ maxHeight: 190 }}>{card.lines.map((l, i) => <div key={i} className="logline" style={{ gridTemplateColumns: "70px 1fr" }}><span className="ts">{l.time}</span><span>{l.text}</span></div>)}</div>}
      {card.type === "actions" && (card.actions.length ? (
        <ol className="acts">{card.actions.map((a) => {
          const d = incident?.decisions?.find((x) => x.action === a.action);
          return (
            <li key={a.action} className={a.held_back ? "held" : ""}>
              <div>
                <b>{a.action}</b>
                <div className="small muted">{a.why} Confidence {a.sure}, effort {a.effort}.</div>
                {a.impact && <div className="small muted">Impact: {a.impact} Risk: {a.risk}</div>}
                {a.source && <div className="small muted">From runbook {a.id} ({a.source.split(" ").slice(1).join(" ")})</div>}
                {a.before && <div className="small before">{a.held_back ? "Held back: " : ""}{a.before.last} before, on {a.before.incident}</div>}
              </div>
              {d ? <Badge kind={d.decision === "accepted" ? "good" : "neutral"}>{d.decision}</Badge> : card.incident && (
                <span className="row"><button className="chip" onClick={() => onDecide(card, a, "accepted")}>Accept</button><button className="chip" onClick={() => onDecide(card, a, "rejected")}>Reject</button></span>
              )}
            </li>
          );
        })}</ol>
      ) : <p className="muted">{card.empty || "No action needed."}</p>)}
    </div>
  );
}

function AgentCard({ a, incident, onDecide, onAsk }) {
  const [name, job] = AGENT[a.agent];
  const cards = a.cards || [];
  const main = (a.agent === "recommendation" && cards.find((c) => c.type === "actions")) || (a.agent === "prediction" && cards.find((c) => c.title === "What is likely next")) || cards[0];
  const rest = cards.filter((c) => c !== main);
  const working = a.status === "working";
  return (
    <section className={`acard ${working ? "working" : ""}`}>
      <header><div><h3>{name}</h3><span className="small muted">{job}</span></div><span className={`dot ${working ? "busy" : "ok"}`}>{working ? "Working" : "Done"}</span></header>
      {a.text && <p className="finding">{a.text}</p>}
      {working && <p className="muted">{a.calls.length ? `Using ${TOOL(a.calls[a.calls.length - 1])}…` : "Thinking…"}</p>}
      {main && <Found card={main} incident={incident} onDecide={onDecide} />}
      {rest.length > 0 && <details><summary className="small">More evidence ({rest.length})</summary>{rest.map((c, i) => <Found key={i} card={c} incident={incident} onDecide={onDecide} />)}</details>}
      {!working && (
        <footer>
          <span className="small muted">Tools: {a.tools?.length ? a.tools.map(TOOL).join(", ") : "none"}{a.by_ai === false ? " · worded by code" : ""}</span>
          <button className="chip" onClick={() => onAsk(`About the ${name.toLowerCase()} finding: `)}>Ask about this</button>
        </footer>
      )}
    </section>
  );
}

function Turn({ t, incident, onDecide, onAsk }) {
  const team = ORDER.map((n) => t.agents.find((a) => a.agent === n)).filter(Boolean);
  const sup = t.agents.find((a) => a.agent === "supervisor");
  const auto = t.trigger !== "user";
  return (
    <article className="turn">
      {auto
        ? <div className="auto">LogPulse started this {t.trigger === "warning" ? "early warning check" : t.trigger === "update" ? "update" : "investigation"} at log time {t.as_of.slice(11, 19)}</div>
        : <div className="me"><div>{t.question}</div><span className="small">as of {t.as_of.slice(11, 19)}</span></div>}
      {t.answer
        ? <div className="answer-box"><b>LogPulse</b><p>{t.answer}</p><span className="small muted">Uses logs up to {t.as_of.slice(11, 19)}{t.seconds ? ` · ${t.seconds}s` : ""}{t.by_ai === false ? " · worded by code" : ""}</span></div>
        : <div className="answer-box pending"><b>LogPulse</b><p className="muted">{sup?.status === "working" ? `${sup.task}…` : team.length ? "The agents are working…" : "Starting…"}</p></div>}
      {team.length > 0 && <div className="team">{team.map((a) => <AgentCard key={a.agent} a={a} incident={incident} onDecide={onDecide} onAsk={onAsk} />)}</div>}
    </article>
  );
}

/* ---------------- live panels ---------------- */
function Activity({ rate, recent }) {
  const W = 600, H = 70, max = Math.max(...rate.map((r) => r.lines), 1);
  const pts = rate.map((r, i) => `${(i / Math.max(rate.length - 1, 1)) * W},${H - (r.lines / max) * (H - 6)}`).join(" ");
  return (
    <section className="card">
      <div className="spread"><h2>Log stream</h2><span className="small muted">lines per minute</span></div>
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" style={{ width: "100%", height: 64, display: "block" }} role="img" aria-label="Log lines per minute">{rate.length > 1 && <polyline points={pts} fill="none" stroke="var(--brown)" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />}</svg>
      <div className="ticker">{recent.length ? recent.slice(-5).map((l, i) => <div key={i}>{l}</div>) : <div className="muted">Press Start to play the logs.</div>}</div>
    </section>
  );
}

function Levels({ levels, onAsk }) {
  return (
    <section className="card">
      <div className="spread"><h2>Normal or anomaly?</h2></div>
      <p className="small muted">Last 5 minutes against the usual level</p>
      {!levels.length && <p className="muted">Nothing yet.</p>}
      {[...levels].sort((a, b) => b.unusual - a.unusual || b.last_5_min - a.last_5_min).map((l) => (
        <button key={l.kind} className="level" onClick={() => onAsk(`Is "${l.title}" normal right now?`)} title="Ask about this">
          <span className="spread"><span>{l.title}</span><Badge kind={l.unusual ? "fail" : "good"}>{l.unusual ? "anomaly" : "normal"}</Badge></span>
          <span className="bar-track"><span className="bar-fill" style={{ display: "block", width: `${Math.min(100, (l.last_5_min / Math.max(l.alert_above, 1)) * 100)}%`, background: l.unusual ? "var(--clay)" : "var(--olive)" }} /></span>
          <span className="small muted">{int(l.last_5_min)} now · alert at {Math.ceil(l.alert_above)}</span>
        </button>
      ))}
    </section>
  );
}

/* ---------------- page ---------------- */
export default function Live() {
  const [s, setS] = useState({ status: "idle", levels: [], incidents: [], rate: [], recent: [], chats: [], speed: 30, pause_on_alert: true });
  const [chats, setChats] = useState([]);
  const [current, setCurrent] = useState(null);
  const [turns, setTurns] = useState({});
  const [unread, setUnread] = useState({});
  const [draft, setDraft] = useState("");
  const [error, setError] = useState(null);
  const [online, setOnline] = useState(true);
  const [graphFor, setGraphFor] = useState(null);
  const box = useRef(null), end = useRef(null);
  const ref = useRef({});
  ref.current = { current, draft, chats };

  const upsert = (c) => setChats((list) => (list.some((x) => x.id === c.id) ? list.map((x) => (x.id === c.id ? { ...x, ...c } : x)) : [c, ...list]));

  useEffect(() => {
    const es = new EventSource("/api/live/events");
    es.onopen = () => setOnline(true);
    es.onerror = () => setOnline(false);
    es.onmessage = (m) => {
      const e = JSON.parse(m.data);
      if (e.type === "state") { setS((p) => ({ ...p, ...e })); if (e.chats) setChats([...e.chats].reverse()); }
      if (e.type === "reset") { setChats([]); setTurns({}); setCurrent(null); setUnread({}); setS((p) => ({ ...p, status: "idle", incidents: [], levels: [], rate: [], recent: [], clock: null, lines: 0 })); }
      if (e.type === "incident") setS((p) => ({ ...p, incidents: p.incidents.some((x) => x.id === e.incident.id) ? p.incidents.map((x) => (x.id === e.incident.id ? e.incident : x)) : [...p.incidents, e.incident] }));
      if (e.type === "chat") {
        upsert(e.chat);
        const r = ref.current, mine = r.chats.find((c) => c.id === r.current)?.by === "you";
        if (e.chat.by === "logpulse" && !(mine && (r.draft || r.chats.find((c) => c.id === r.current)?.busy))) setCurrent(e.chat.id);
      }
      if (e.type === "turn") {
        upsert(e.summary);
        setTurns((p) => { const list = [...(p[e.chat] || [])]; list[e.n] = e.turn; return { ...p, [e.chat]: list }; });
        if (e.turn.status !== "working" && ref.current.current !== e.chat) setUnread((u) => ({ ...u, [e.chat]: true }));
      }
    };
    return () => es.close();
  }, []);

  useEffect(() => {
    if (!current) return;
    setUnread((u) => ({ ...u, [current]: false }));
    fetch(`/api/live/chats/${current}`).then((r) => (r.ok ? r.json() : null)).then((c) => c && setTurns((p) => ({ ...p, [current]: c.turns })));
  }, [current]);
  const shown = (turns[current] || []).filter(Boolean);
  useEffect(() => { end.current?.scrollTo({ top: end.current.scrollHeight, behavior: "smooth" }); }, [current, shown.length]);

  const act = (fn) => fn().catch((e) => setError(e.message));
  const control = (action, value) => act(async () => { setError(null); setS({ ...s, ...(await post("/control", { action, value })) }); });
  const newChat = async () => { const c = await post("/chats"); upsert({ ...c, turns: 0, busy: false }); setTurns((p) => ({ ...p, [c.id]: [] })); setCurrent(c.id); box.current?.focus(); return c.id; };
  const send = (text) => act(async () => {
    const q = (text ?? draft).trim();
    if (!q) return;
    setError(null);
    const id = current || (await newChat());
    await post(`/chats/${id}/messages`, { text: q });
    setDraft("");
  });
  const startAsk = (text) => { setDraft(text); box.current?.focus(); };
  const decide = (card, a, decision) => act(() => post(`/incidents/${card.incident}/decisions`, { action: a.action, action_id: a.id, problem: card.problem, decision }));

  const chat = chats.find((c) => c.id === current);
  const incident = s.incidents.find((i) => i.id === chat?.incident_id);
  const running = s.status === "running";
  const auto = chats.filter((c) => c.by === "logpulse"), mine = chats.filter((c) => c.by === "you");

  return (
    <div className="live">
      <div className="live-head">
        <div>
          <h1>Live assistant</h1>
          <div className="small muted">HDFS storage logs, replayed as if live{s.lines ? ` · ${int(s.lines)} lines read · ${int(s.scored)} pieces predicted` : ""}</div>
        </div>
        <div className="row">
          <span className={`clock ${running ? "" : "off"}`}>{s.clock ? s.clock.slice(11) : "--:--:--"}</span>
          {running ? <button className="btn" onClick={() => control("pause")}>Pause</button> : <button className="btn" onClick={() => control("start")}>{s.status === "idle" ? "Start" : s.status === "finished" ? "Start again" : "Continue"}</button>}
          <button className="btn alt" onClick={() => control("skip")}>Skip to next incident</button>
          <Seg value={s.speed} options={SPEEDS} onChange={(v) => control("speed", v)} />
          <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={s.pause_on_alert} onChange={(e) => control("pause_on_alert", e.target.checked ? 1 : 0)} />Pause on alert</label>
          <button className="chip" onClick={() => control("reset")}>Reset</button>
          <button className="chip" title="Stop using the saved Accept and Reject choices" onClick={() => act(() => post("/decisions/forget"))}>Forget decisions</button>
        </div>
      </div>
      {!online && <div className="callout crit">The backend is not connected. Start it, then reload this page.</div>}
      {s.status === "paused" && <div className="callout paused"><b>{s.reason || "Paused"}.</b> Press Continue when you are ready.</div>}
      {error && <div className="callout crit">{error}</div>}

      <div className="live-main">
        <aside className="card chats">
          <button className="btn" onClick={() => act(newChat)}>+ New chat</button>
          <div className="label">Incidents</div>
          {!auto.length && <p className="small muted">None yet. They appear here when something unusual happens.</p>}
          {auto.map((c) => {
            const i = s.incidents.find((x) => x.id === c.incident_id);
            const [kind, word] = LABEL[i?.label] || LABEL.anomaly;
            return (
              <button key={c.id} className={`chat ${c.id === current ? "on" : ""}`} onClick={() => setCurrent(c.id)}>
                <span className="spread"><span className="row" style={{ gap: 6 }}><Badge kind={kind}>{word}</Badge>{i && <Risk i={i} />}</span>{c.busy ? <span className="small muted">working…</span> : unread[c.id] ? <span className="new">new</span> : null}</span>
                <b>{i?.title || c.title}</b>
                <span className="small muted">{c.incident_id}{i ? ` · ${i.opened.slice(11, 16)} · ${int(i.pieces)} pieces` : ""}</span>
              </button>
            );
          })}
          <div className="label">Your chats</div>
          {!mine.length && <p className="small muted">Ask anything, anytime.</p>}
          {mine.map((c) => <button key={c.id} className={`chat ${c.id === current ? "on" : ""}`} onClick={() => setCurrent(c.id)}><span className="spread"><b>{c.title}</b>{c.busy ? <span className="small muted">working…</span> : unread[c.id] ? <span className="new">new</span> : null}</span></button>)}
        </aside>

        <section className="card conv">
          <header className="spread"><h2>{chat ? chat.title : "Chat"} {incident && <Risk i={incident} />}</h2>{incident && <span className="row" style={{ gap: 8 }}><button className={`chip ${graphFor === incident.id ? "on" : ""}`} aria-pressed={graphFor === incident.id} onClick={() => setGraphFor(graphFor === incident.id ? null : incident.id)}>Evidence graph</button><button className="chip" onClick={() => act(() => post(`/incidents/${incident.id}/investigate`))}>Investigate again</button></span>}</header>
          {incident && graphFor === incident.id && <EvidenceGraph incident={incident} clock={s.clock} />}
          <div className="scroll" ref={end}>
            {!shown.length && (
              <div className="empty">
                <p>{s.status === "idle" ? "Press Start. LogPulse will open a chat by itself when something unusual happens." : "Ask a question about what is happening."}</p>
                {s.status !== "idle" && <div className="row" style={{ justifyContent: "center" }}>{SUGGEST.map((q) => <button key={q} className="chip" onClick={() => send(q)}>{q}</button>)}</div>}
              </div>
            )}
            {shown.map((t, i) => <Turn key={i} t={t} incident={incident} onDecide={decide} onAsk={startAsk} />)}
          </div>
          <form className="ask" onSubmit={(e) => { e.preventDefault(); send(); }}>
            <input ref={box} aria-label="Ask LogPulse" placeholder={chat?.incident_id ? `Ask about ${chat.incident_id}` : "Ask about the logs"} value={draft} maxLength={600} onChange={(e) => setDraft(e.target.value)} />
            <button className="btn" disabled={!draft.trim()}>Send</button>
          </form>
        </section>
        <div className="side-panels"><Levels levels={s.levels} onAsk={startAsk} /><Activity rate={s.rate} recent={s.recent} /></div>
      </div>
    </div>
  );
}
