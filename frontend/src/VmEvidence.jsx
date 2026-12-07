import { useFetch } from "./api.js";
import { hhmmss, sec, RUN_LABEL, dt } from "./format.js";
import { Badge } from "./ui.jsx";

/** All log lines of one VM, with the time gap between consecutive lines. Big gaps are highlighted. */
export default function VmEvidence({ id, gapAt = 5 }) {
  const { data, err, loading } = useFetch(id ? `/api/vm/${id}` : null);
  if (!id) return <div className="empty">Select a VM to see its log lines.</div>;
  if (err) return <div className="callout crit">Could not load VM {id}: {err}</div>;
  if (loading || !data) return <div className="empty">Loading log lines…</div>;
  const s = data.session;
  let prev = null;
  return (
    <div className="stack" style={{ gap: 10 }}>
      <div className="spread">
        <div>
          <div className="mono" style={{ fontWeight: 600 }}>{s.instance_id}</div>
          <div className="small muted">{RUN_LABEL[s.source]} · started {dt(s.start)} · {data.lines.length} lines</div>
        </div>
        <div className="row">
          {s.label_strict ? <Badge kind="fail">labelled failure</Badge> : <Badge kind="neutral">not labelled</Badge>}
          {s.flag_slow && <Badge kind="high">flagged slow</Badge>}
        </div>
      </div>
      {s.reason && <div className="callout crit">{s.reason}</div>}
      <div className="loglines">
        {data.lines.map((l, i) => {
          const t = new Date(l.timestamp.replace(" ", "T")).getTime();
          const gap = prev == null ? 0 : (t - prev) / 1000;
          prev = t;
          return (
            <div key={i}>
              {gap >= gapAt && <div className="gapline">⏱ {sec(gap)} with no progress</div>}
              <div className={`logline ${gap >= gapAt ? "hl" : ""}`}>
                <span className="ts">{hhmmss(l.timestamp)}</span>
                <span className={`lvl lvl-${l.level}`}>{l.level}</span>
                <span className="faint">{l.template_id}</span>
                <span>{l.message.replace(/^\[instance: [0-9a-f-]{36}\]\s*/, "")}</span>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
