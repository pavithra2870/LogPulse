import { useState } from "react";
import { useSections } from "../api.js";
import { PhaseBars } from "../charts.jsx";
import { sec, shortId } from "../format.js";
import { Badge, Card, Loading, PageHead } from "../ui.jsx";
import VmEvidence from "../VmEvidence.jsx";

const SHOW = ["claim", "claim_to_image", "image_to_boot", "boot_to_ready"];
const COLORS = ["var(--s2)", "var(--s3)", "var(--s4)", "var(--s1)"];
const SHORT = { claim: "Claim resources", claim_to_image: "Prepare", image_to_boot: "Disk image → VM start", boot_to_ready: "VM start → ready" };

export default function Lifecycle() {
  const [d, err] = useSections("lifecycle", "anomalies");
  const [vm, setVm] = useState(null);
  if (!d) return <Loading err={err} />;
  const { lifecycle: L, anomalies } = d;
  const ph = Object.fromEntries(L.phases.map((p) => [p.phase, p]));
  const phases = SHOW.map((k) => ({ key: k, label: SHORT[k] }));

  const flagged = anomalies.instances;
  const rows = [
    { name: "Normal VM (median)", values: Object.fromEntries(SHOW.map((k) => [k, ph[k].normal.median])) },
    { name: "Normal VM (slowest)", values: Object.fromEntries(SHOW.map((k) => [k, ph[k].normal.max])) },
    ...flagged.map((a) => ({
      name: `${shortId(a.instance_id)}${a.label_strict ? " ●" : ""}`,
      values: Object.fromEntries(SHOW.map((k) => [k, ph[k].faulty[a.instance_id] ?? 0])),
      hot: true,
    })),
  ];

  const img = ph.image_to_boot;
  const slowest = Math.max(...flagged.filter((a) => a.label_strict).map((a) => img.faulty[a.instance_id] || 0));

  return (
    <div className="stack">
      <PageHead eyebrow="Evidence · where exactly it breaks" title="VM lifecycle">
        Every VM follows the same path: claim resources, create the disk image, boot, plug network, run, terminate. Timing each step shows
        exactly where the injected failures hurt.
      </PageHead>

      <Card title="What every VM goes through">
        <div className="row">
          {["Reserve memory and disk", "Create disk image", "Start VM", "Connect network", "Running", "Shut down"].map((t, i) => (
            <span key={t} className="row">{i > 0 && <span aria-hidden="true">→</span>}<span className="step" style={i === 1 || i === 2 ? { background: "var(--crit-bg)", borderColor: "var(--clay)" } : null}>{t}</span></span>
          ))}
        </div>
        <p className="muted mt">Highlighted: the step that slows down when a VM fails.</p>
      </Card>

      <Card title="Step timings: normal vs flagged VMs" sub="Each bar = one VM, split into its boot steps. ● = confirmed failure.">
        <PhaseBars rows={rows} phases={phases} colors={COLORS} />
        <div className="legend mt">
          {phases.map((p, i) => <span key={p.key}><i className="swatch" style={{ background: COLORS[i] }} />{p.label}</span>)}
        </div>
        <div className="callout crit mt">
          <b>Root-cause step:</b> “Disk image → VM start” takes {sec(img.normal.median)} normally (never above {sec(img.normal.max)}), but up to{" "}
          {sec(slowest)} in failing VMs, which is {(slowest / img.normal.median).toFixed(1)}× slower. All other steps stay normal, which points at
          image creation / the hypervisor boot path, not scheduling or networking.
        </div>
      </Card>

      <div className="stack">
        <Card title="Normal range per step" sub="Learned from 1,871 normal VMs">
          <div className="table-wrap">
            <table>
              <thead><tr><th>Step</th><th className="num">Typical</th><th className="num">99% under</th><th className="num">Slowest</th><th className="num">Flagged VMs</th></tr></thead>
              <tbody>
                {L.phases.map((p) => {
                  const f = Object.values(p.faulty).filter((v) => v != null);
                  const bad = f.some((v) => v > p.normal.max);
                  return (
                    <tr key={p.phase}>
                      <td>{p.label.replaceAll("->", "→")}</td>
                      <td className="num">{sec(p.normal.median, 2)}</td>
                      <td className="num">{sec(p.normal.p99, 2)}</td>
                      <td className="num">{sec(p.normal.max, 2)}</td>
                      <td className="num">{f.length ? <span style={{ color: bad ? "var(--crit)" : "inherit", fontWeight: bad ? 600 : 400 }}>{sec(Math.min(...f), 1)}–{sec(Math.max(...f), 1)}</span> : "–"} {bad && <Badge kind="fail">outside</Badge>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>
        <Card title="Inspect a VM" sub="Pick a flagged VM to read its full log trail"
          right={<select value={vm || ""} onChange={(e) => setVm(e.target.value || null)}>
            <option value="">Choose VM…</option>
            {flagged.map((a) => <option key={a.instance_id} value={a.instance_id}>{shortId(a.instance_id)}{a.label_strict ? " (labelled)" : ""}</option>)}
          </select>}>
          <VmEvidence id={vm || flagged[0]?.instance_id} />
        </Card>
      </div>
    </div>
  );
}
