import { useEffect, useState } from "react";

const W = 900, BOX = 250, H = 46, GAP = 14, X = [0, 325, 650];
const COLUMNS = ["Happened around it", "The problem", "Servers holding these pieces"];
const LINE = { kept: ["var(--ink)", 2, undefined], rejected: ["var(--rule)", 1.5, "5 4"], watch: ["var(--mustard)", 2, "5 4"], holds: ["var(--normal)", 1.5, undefined] };
const cut = (s, n) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

/* Boxes and lines for one incident. Solid dark line = a link that passed the check, dashed = rejected. */
export default function EvidenceGraph({ incident, clock }) {
  const [g, setG] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    let live = true;
    fetch(`/api/live/incidents/${incident.id}/graph`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error("Could not build the graph. Restart the backend?"))))
      .then((d) => live && (setG(d), setError(null)))
      .catch((e) => live && setError(e.message));
    return () => { live = false; };
  }, [incident.id, incident.pieces, clock?.slice(0, 16)]);

  if (error) return <div className="graph small muted">{error}</div>;
  if (!g) return <div className="graph small muted">Building the graph…</div>;
  const columns = [0, 1, 2].map((c) => g.nodes.filter((n) => n.column === c));
  const rows = Math.max(...columns.map((c) => c.length), 1);
  const height = 24 + rows * (H + GAP);
  const at = {};
  columns.forEach((list, c) => list.forEach((n, i) => { at[n.id] = [X[c], 24 + ((rows - list.length) * (H + GAP)) / 2 + i * (H + GAP)]; }));
  return (
    <div className="graph">
      <svg viewBox={`0 0 ${W} ${height}`} style={{ width: "100%", display: "block" }} role="img" aria-label={`Evidence graph for ${g.incident}`}>
        {columns.map((list, c) => (list.length ? <text key={c} x={X[c]} y={12} className="graph-head">{COLUMNS[c]}</text> : null))}
        {g.edges.map((e) => {
          const [x1, y1] = at[e.from], [x2, y2] = at[e.to];
          const [stroke, width, dash] = LINE[e.kind];
          return (
            <path key={`${e.from}-${e.to}`} d={`M${x1 + BOX} ${y1 + H / 2} C ${x1 + BOX + 38} ${y1 + H / 2}, ${x2 - 38} ${y2 + H / 2}, ${x2} ${y2 + H / 2}`} fill="none" stroke={stroke} strokeWidth={width} strokeDasharray={dash}>
              <title>{e.label}{e.check ? ` (${e.check})` : ""}</title>
            </path>
          );
        })}
        {g.nodes.map((n) => {
          const [x, y] = at[n.id];
          const edge = g.edges.find((e) => e.from === n.id && n.column === 0) || g.edges.find((e) => e.to === n.id && n.column === 2);
          return (
            <g key={n.id}>
              <rect x={x + 0.75} y={y} width={BOX - 1.5} height={H} rx={5} fill={n.column === 1 ? "var(--sand)" : "var(--card)"} stroke={edge?.kind === "kept" || n.column === 1 ? "var(--ink)" : "var(--rule)"} strokeWidth={1.5} />
              <text x={x + 10} y={y + 19} className="graph-title">{cut(n.title, 33)}</text>
              <text x={x + 10} y={y + 36} className="graph-sub">{cut(n.column === 2 ? `${edge.label} · ${n.sub}` : n.sub, 40)}</text>
              <title>{n.title}: {n.sub}{edge ? `. ${edge.label}${edge.check ? ` (${edge.check})` : ""}` : ""}</title>
            </g>
          );
        })}
      </svg>
      <ul className="graph-links small">
        {g.edges.filter((e) => e.kind !== "holds").map((e) => {
          const n = g.nodes.find((x) => x.id === e.from);
          return <li key={e.from}><b>{e.kind === "kept" ? "✓ Linked" : e.kind === "watch" ? "Watching" : "✕ Not linked"}:</b> {n.title.toLowerCase()} ({n.sub}), {e.label}{e.check && e.check !== "kept" ? `. ${e.check.replace("rejected: ", "Rejected: ")}` : ""}</li>;
        })}
      </ul>
      <div className="small muted">A link means the two go together and one came first, not proven cause. Every piece is held by several servers, so a server here is not necessarily at fault.</div>
    </div>
  );
}
