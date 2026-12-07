export function PageHead({ eyebrow, title, children, right }) {
  return (
    <div className="page-head">
      <div>
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h1>{title}</h1>
        {children && <p>{children}</p>}
      </div>
      {right}
    </div>
  );
}

export function Card({ title, sub, right, children, className = "", style }) {
  return (
    <section className={`card ${className}`} style={style}>
      {(title || right) && (
        <div className="card-head">
          <div>
            {title && <h2>{title}</h2>}
            {sub && <p>{sub}</p>}
          </div>
          {right}
        </div>
      )}
      {children}
    </section>
  );
}

export function Kpi({ label, value, sub }) {
  return (
    <div className="card kpi">
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      {sub && <div className="sub">{sub}</div>}
    </div>
  );
}

const ICON = { high: "▲", medium: "●", low: "◆", pass: "✓", warn: "!", fail: "✕" };
export function Badge({ kind = "neutral", children }) {
  return <span className={`badge b-${kind}`}>{ICON[kind] && <span aria-hidden>{ICON[kind]}</span>}{children}</span>;
}

export function Seg({ value, options, onChange }) {
  return (
    <div className="seg" role="tablist">
      {options.map((o) => (
        <button key={o.value} className={o.value === value ? "on" : ""} onClick={() => onChange(o.value)}>{o.label}</button>
      ))}
    </div>
  );
}

export function Loading({ err }) {
  if (err)
    return (
      <div className="card callout crit">
        <b>Could not load data:</b> {err}
        <div className="small mt">Is the backend running? <code>venv\Scripts\uvicorn backend.api.main:app --port 8000</code></div>
      </div>
    );
  return <div className="empty">Loading…</div>;
}
