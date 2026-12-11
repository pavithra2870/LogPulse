// Small hand-built SVG charts: thin marks, recessive axes, hover tooltips.
import { useLayoutEffect, useRef, useState } from "react";

function useWidth() {
  const ref = useRef(null);
  const [w, setW] = useState(600);
  useLayoutEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(240, e.contentRect.width)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

const scale = (d0, d1, r0, r1) => (v) => (d1 === d0 ? (r0 + r1) / 2 : r0 + ((v - d0) / (d1 - d0)) * (r1 - r0));

function niceTicks(min, max, n = 4) {
  if (max <= min) return [min];
  const step0 = (max - min) / n;
  const mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= step0) || step0;
  const out = [];
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) out.push(+v.toFixed(10));
  return out;
}

function Tooltip({ tip }) {
  if (!tip) return null;
  return (
    <div className="tooltip" style={{ left: tip.x, top: tip.y }}>
      {tip.content}
    </div>
  );
}

/* ---------------- Time series (line + area) with flagged points ---------------- */
export function TimeSeries({ rows, height = 220, color = "var(--accent)", yFmt = (v) => v, xFmt, tipFmt, band, marks = [], strip }) {
  const [ref, W] = useWidth();
  const [tip, setTip] = useState(null);
  const m = { t: 10, r: 12, b: strip ? 42 : 24, l: 44 };
  if (!rows.length) return <div ref={ref} className="empty">No data</div>;
  const xs = rows.map((r) => r.x), ys = rows.map((r) => r.y ?? 0);
  const yMax = Math.max(...ys, band ? band[1] : 0) * (marks.length ? 1.2 : 1.1) || 1;
  const x = scale(xs[0], xs[xs.length - 1], m.l, W - m.r);
  const y = scale(0, yMax, height - m.b, m.t);
  const line = rows.map((r, i) => `${i ? "L" : "M"}${x(r.x).toFixed(1)},${y(r.y ?? 0).toFixed(1)}`).join("");
  const area = `${line}L${x(xs[xs.length - 1])},${y(0)}L${x(xs[0])},${y(0)}Z`;
  const yt = niceTicks(0, yMax, 4);
  const xt = Array.from({ length: 6 }, (_, i) => xs[0] + ((xs[xs.length - 1] - xs[0]) * i) / 5);

  const onMove = (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const px = e.clientX - rect.left;
    let best = 0, bd = Infinity;
    rows.forEach((r, i) => { const d = Math.abs(x(r.x) - px); if (d < bd) { bd = d; best = i; } });
    const r = rows[best];
    setTip({ x: x(r.x), y: y(r.y ?? 0), i: best, content: tipFmt ? tipFmt(r) : `${yFmt(r.y)}` });
  };

  return (
    <div ref={ref} className="chart">
      <svg viewBox={`0 0 ${W} ${height}`} height={height} onMouseMove={onMove} onMouseLeave={() => setTip(null)}>
        {yt.map((t) => (
          <g key={t} className="axis">
            <line className="grid-line" x1={m.l} x2={W - m.r} y1={y(t)} y2={y(t)} />
            <text x={m.l - 8} y={y(t) + 4} textAnchor="end">{yFmt(t)}</text>
          </g>
        ))}
        {band && <rect x={m.l} width={W - m.l - m.r} y={y(band[1])} height={Math.max(0, y(band[0]) - y(band[1]))} fill="var(--band)" />}
        <path d={area} fill={color} opacity="0.08" />
        <path d={line} fill="none" stroke={color} strokeWidth="1.6" strokeLinejoin="round" />
        {rows.map((r, i) => r.flag && (
          <circle key={i} cx={x(r.x)} cy={y(r.y ?? 0)} r="5" fill="var(--fault)" stroke="var(--surface)" strokeWidth="2" />
        ))}
        {strip && (
          <g>
            <rect x={m.l} width={W - m.l - m.r} y={height - m.b + 4} height="12" fill="var(--sunk)" />
            {rows.map((r, i) => strip(r) && (
              <rect key={i} x={x(r.x)} width={Math.max(1, Math.min(x(xs[1]) - m.l, W - m.r - x(r.x)))} y={height - m.b + 4} height="12" fill={strip(r)} />
            ))}
          </g>
        )}
        <g className="axis">
          {xt.map((t, i) => (
            <text key={i} x={x(t)} y={height - 6} textAnchor={i === 0 ? "start" : i === 5 ? "end" : "middle"}>{xFmt ? xFmt(t) : t}</text>
          ))}
        </g>
        {marks.map((k) => {
          const right = x(k.x) > W * 0.6;
          return (
            <g key={k.label}>
              <line x1={x(k.x)} x2={x(k.x)} y1={m.t} y2={height - m.b} stroke="var(--ink)" strokeWidth="1.5" strokeDasharray="4 3" />
              <text x={x(k.x) + (right ? 10 : -10)} y={m.t + 10} textAnchor={right ? "start" : "end"} fontSize="13" fontWeight="700" fill="var(--ink)">{k.label}</text>
            </g>
          );
        })}
        {tip && <line x1={tip.x} x2={tip.x} y1={m.t} y2={height - m.b} stroke="var(--text-3)" strokeDasharray="3 3" />}
        {tip && <circle cx={tip.x} cy={tip.y} r="4" fill={color} stroke="var(--surface)" strokeWidth="2" />}
      </svg>
      <Tooltip tip={tip} />
    </div>
  );
}

/* ---------------- Strip plot: one dot per VM on a value axis, grouped in rows ---------------- */
export function StripPlot({ groups, height = 230, xLabel, band, onPick, fmt = (v) => `${v.toFixed(1)}s` }) {
  const [ref, W] = useWidth();
  const [tip, setTip] = useState(null);
  const m = { t: 8, r: 16, b: 34, l: 150 };
  const all = groups.flatMap((g) => g.points.map((p) => p.v));
  if (!all.length) return <div ref={ref} className="empty">No data</div>;
  const lo = Math.min(...all, band ? band[0] : Infinity), hi = Math.max(...all, band ? band[1] : -Infinity);
  const pad = (hi - lo) * 0.04 || 1;
  const x = scale(lo - pad, hi + pad, m.l, W - m.r);
  const rowH = (height - m.t - m.b) / groups.length;
  const ticks = niceTicks(lo - pad, hi + pad, 6);
  // deterministic jitter
  const jit = (i) => (((i * 9301 + 49297) % 233280) / 233280 - 0.5) * rowH * 0.55;

  return (
    <div ref={ref} className="chart">
      <svg viewBox={`0 0 ${W} ${height}`} height={height} onMouseLeave={() => setTip(null)}>
        {band && <rect x={x(band[0])} width={Math.max(1, x(band[1]) - x(band[0]))} y={m.t} height={height - m.t - m.b} fill="var(--band)" />}
        {ticks.map((t) => (
          <g key={t} className="axis">
            <line className="grid-line" x1={x(t)} x2={x(t)} y1={m.t} y2={height - m.b} />
            <text x={x(t)} y={height - m.b + 16} textAnchor="middle">{fmt(t)}</text>
          </g>
        ))}
        {xLabel && <text x={(m.l + W - m.r) / 2} y={height - 2} textAnchor="middle" fill="var(--text-2)" fontSize="11">{xLabel}</text>}
        {groups.map((g, gi) => {
          const cy = m.t + rowH * gi + rowH / 2;
          return (
            <g key={g.name}>
              <text x={m.l - 12} y={cy - 2} textAnchor="end" fontSize="12" fill="var(--text)" fontWeight="500">{g.name}</text>
              <text x={m.l - 12} y={cy + 13} textAnchor="end" fontSize="11" fill="var(--text-3)">{g.points.length.toLocaleString()} VMs</text>
              {g.points.map((p, i) => (
                <circle key={p.id + i} cx={x(p.v)} cy={cy + (p.hot ? 0 : jit(i))} r={p.hot ? 6 : 3}
                  fill={p.hot ? "var(--fault)" : g.color} opacity={p.hot ? 1 : 0.55}
                  stroke={p.hot ? "var(--surface)" : "none"} strokeWidth="2"
                  style={{ cursor: onPick ? "pointer" : "default" }}
                  onMouseEnter={() => setTip({ x: x(p.v), y: cy, content: <><b>{p.label}</b> · {fmt(p.v)}</> })}
                  onClick={() => onPick && onPick(p)} />
              ))}
            </g>
          );
        })}
      </svg>
      <Tooltip tip={tip} />
    </div>
  );
}

/* ---------------- Horizontal bar list (HTML) ---------------- */
export function BarList({ items, fmt = (v) => v.toLocaleString(), color }) {
  const max = Math.max(...items.map((i) => i.value)) || 1;
  return (
    <div>
      {items.map((it) => (
        <div className="bar-row" key={it.label} title={it.title || it.label}>
          <div style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{it.label}</div>
          <div className="bar-track"><div className="bar-fill" style={{ width: `${(it.value / max) * 100}%`, background: it.color || color }} /></div>
          <div className="num" style={{ textAlign: "right", fontVariantNumeric: "tabular-nums" }}>{fmt(it.value)}</div>
        </div>
      ))}
    </div>
  );
}

/* ---------------- Histogram (share of requests per bin) ---------------- */
export function Histogram({ bins, counts, height = 180, color = "var(--accent)", fmtBin }) {
  const [ref, W] = useWidth();
  const [tip, setTip] = useState(null);
  const m = { t: 8, r: 8, b: 24, l: 40 };
  const total = counts.reduce((a, b) => a + b, 0) || 1;
  const share = counts.map((c) => c / total);
  const yMax = Math.max(...share) * 1.1 || 1;
  const n = counts.length;
  const bw = (W - m.l - m.r) / n;
  const y = scale(0, yMax, height - m.b, m.t);
  return (
    <div ref={ref} className="chart">
      <svg viewBox={`0 0 ${W} ${height}`} height={height} onMouseLeave={() => setTip(null)}>
        {niceTicks(0, yMax, 3).map((t) => (
          <g key={t} className="axis">
            <line className="grid-line" x1={m.l} x2={W - m.r} y1={y(t)} y2={y(t)} />
            <text x={m.l - 6} y={y(t) + 4} textAnchor="end">{Math.round(t * 100)}%</text>
          </g>
        ))}
        {share.map((s, i) => (
          <rect key={i} x={m.l + i * bw + 1} width={Math.max(1, bw - 2)} y={y(s)} height={Math.max(0, y(0) - y(s))} rx="2" fill={color}
            onMouseEnter={() => setTip({ x: m.l + i * bw + bw / 2, y: y(s), content: <><b>{fmtBin(bins[i], bins[i + 1])}</b> · {(s * 100).toFixed(1)}% ({counts[i].toLocaleString()})</> })} />
        ))}
        <g className="axis">
          {bins.slice(0, -1).map((b, i) => i % 4 === 0 && <text key={i} x={m.l + i * bw} y={height - 6}>{fmtBin(b)}</text>)}
        </g>
      </svg>
      <Tooltip tip={tip} />
    </div>
  );
}

/* ---------------- Phase bars: each row = stacked lifecycle phases (Gantt-like) ---------------- */
export function PhaseBars({ rows, phases, colors, height }) {
  const [ref, W] = useWidth();
  const [tip, setTip] = useState(null);
  const rowH = 34;
  const H = height || rows.length * rowH + 30;
  const m = { t: 4, r: 60, b: 26, l: 150 };
  const total = (r) => phases.reduce((a, p) => a + (r.values[p.key] || 0), 0);
  const max = Math.max(...rows.map(total)) * 1.02;
  const x = scale(0, max, m.l, W - m.r);
  return (
    <div ref={ref} className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} height={H} onMouseLeave={() => setTip(null)}>
        {niceTicks(0, max, 6).map((t) => (
          <g key={t} className="axis">
            <line className="grid-line" x1={x(t)} x2={x(t)} y1={m.t} y2={H - m.b} />
            <text x={x(t)} y={H - 8} textAnchor="middle">{t}s</text>
          </g>
        ))}
        {rows.map((r, ri) => {
          let acc = 0;
          const cy = m.t + ri * rowH;
          return (
            <g key={r.name}>
              <text x={m.l - 12} y={cy + rowH / 2 + 4} textAnchor="end" fontSize="12" fill={r.hot ? "var(--crit)" : "var(--text)"} fontWeight={r.hot ? 600 : 500} className="mono">{r.name}</text>
              {phases.map((p, pi) => {
                const v = r.values[p.key] || 0;
                const x0 = x(acc); acc += v;
                const w = Math.max(0, x(acc) - x0 - 2);
                return (
                  <rect key={p.key} x={x0} y={cy + 7} width={w} height={rowH - 14} rx={pi === phases.length - 1 ? 4 : 1} fill={colors[pi]}
                    onMouseEnter={() => setTip({ x: x0 + w / 2, y: cy + 7, content: <><b>{p.label}</b> · {v.toFixed(2)}s</> })} />
                );
              })}
              <text x={x(acc) + 6} y={cy + rowH / 2 + 4} fontSize="12" fill="var(--text-2)" className="mono">{acc.toFixed(1)}s</text>
            </g>
          );
        })}
      </svg>
      <Tooltip tip={tip} />
    </div>
  );
}
