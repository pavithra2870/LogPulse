import { useEffect, useState } from "react";
import { useFetch } from "../api.js";
import { int, RUN_LABEL } from "../format.js";
import { Card, PageHead, Seg } from "../ui.jsx";

const PAGE = 100;

export default function Logs({ arg }) {
  const init = Object.fromEntries(new URLSearchParams(arg || ""));
  const [f, setF] = useState({ source: "", level: "", service: "", template_id: init.template || "", q: "" });
  const [qDraft, setQDraft] = useState("");
  const [offset, setOffset] = useState(0);

  useEffect(() => { setF((x) => ({ ...x, template_id: init.template || "" })); setOffset(0); }, [arg]);
  useEffect(() => { const t = setTimeout(() => { setF((x) => ({ ...x, q: qDraft })); setOffset(0); }, 300); return () => clearTimeout(t); }, [qDraft]);

  const params = new URLSearchParams({ limit: PAGE, offset });
  Object.entries(f).forEach(([k, v]) => v && params.set(k, v));
  const { data, err, loading } = useFetch(`/api/logs?${params}`);
  const set = (k) => (v) => { setF((x) => ({ ...x, [k]: v })); setOffset(0); };

  return (
    <div className="stack">
      <PageHead eyebrow="Raw evidence" title="Log explorer">Search all 207,820 parsed log lines.</PageHead>
      <Card>
        <div className="row" style={{ marginBottom: 12 }}>
          <Seg value={f.source} onChange={set("source")} options={[{ value: "", label: "All runs" }, { value: "normal1", label: "Normal 1" }, { value: "normal2", label: "Normal 2" }, { value: "abnormal", label: "Failure run" }]} />
          <Seg value={f.level} onChange={set("level")} options={[{ value: "", label: "All levels" }, { value: "WARNING", label: "Warning" }, { value: "ERROR,CRITICAL", label: "Error" }]} />
          <select value={f.service} onChange={(e) => set("service")(e.target.value)}>
            <option value="">All services</option><option>nova-api</option><option>nova-compute</option><option>nova-scheduler</option>
          </select>
          <input type="search" placeholder="Search message text…" value={qDraft} onChange={(e) => setQDraft(e.target.value)} />
          {f.template_id && <button className="btn" onClick={() => set("template_id")("")}>Template {f.template_id} ✕</button>}
          <span className="faint small" style={{ marginLeft: "auto" }}>{data ? `${int(data.total)} matching lines` : loading ? "Searching…" : ""}</span>
        </div>
        {err && <div className="callout crit">{err}</div>}
        <div className="table-wrap" style={{ maxHeight: 620 }}>
          <table>
            <thead><tr><th>Time</th><th>Run</th><th>Level</th><th>Service</th><th>Event</th><th>Message</th></tr></thead>
            <tbody>
              {data?.rows.map((r, i) => (
                <tr key={i}>
                  <td className="mono" style={{ whiteSpace: "nowrap" }}>{r.timestamp.slice(5, 23)}</td>
                  <td className="small">{RUN_LABEL[r.source]}</td>
                  <td><span className={`lvl lvl-${r.level}`}>{r.level}</span></td>
                  <td className="small">{r.service.replace("nova-", "")}</td>
                  <td><code>{r.template_id}</code></td>
                  <td className="tpl">{r.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {data && data.total > PAGE && (
          <div className="row mt">
            <button className="btn" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>← Prev</button>
            <span className="small muted">{int(offset + 1)}–{int(Math.min(offset + PAGE, data.total))} of {int(data.total)}</span>
            <button className="btn" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Next →</button>
          </div>
        )}
      </Card>
    </div>
  );
}
