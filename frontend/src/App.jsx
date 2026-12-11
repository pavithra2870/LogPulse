import { useEffect, useState } from "react";
import { go, navigate, readRoute, switchDataset } from "./nav.js";
import Agent from "./pages/Agent.jsx";
import Live from "./pages/Live.jsx";
import Team from "./pages/Team.jsx";
import Lab from "./pages/Lab.jsx";
import Results from "./pages/Results.jsx";
import { PageHead } from "./ui.jsx";
import Overview from "./pages/Overview.jsx";
import Explore, { HExplore } from "./pages/Explore.jsx";
import Format from "./pages/Format.jsx";
import Anomalies from "./pages/Anomalies.jsx";
import Lifecycle from "./pages/Lifecycle.jsx";
import Quality from "./pages/Quality.jsx";
import Logs from "./pages/Logs.jsx";
import { HAnomalies, HLogs, HNodes, HOverview, HQuality } from "./pages/Hdfs.jsx";

const Pipeline = () => (
  <div className="stack">
    <PageHead title="Analysis pipeline">How raw logs become findings. Both datasets go through the same six steps.</PageHead>
    <div className="card"><img src="/pipeline.svg" alt="Six steps: collect, parse, group, measure, detect, check. Results feed the dashboard and the log analysis agent." style={{ width: "100%", display: "block" }} /></div>
  </div>
);

const FunnelOpenStack = () => (
  <div className="stack">
    <PageHead title="Funnel analysis">How the logs narrow down to real failures, and where things drop out along the way.</PageHead>
    <div className="card"><img src="/funnel-openstack.svg" alt="OpenStack funnels. 207,820 log lines narrow to 5 slow VMs, of which 4 are confirmed failures. All 4 failed VMs complete every lifecycle stage." style={{ width: "100%", display: "block" }} /></div>
  </div>
);

const FunnelHdfs = () => (
  <div className="stack">
    <PageHead title="Funnel analysis">How the logs narrow down to real failures, and where things drop out along the way.</PageHead>
    <div className="card"><img src="/funnel-hdfs.svg" alt="HDFS funnels. 11.2 million log lines narrow to 18,848 flagged blocks, of which 16,838 are real failures. 37% of failed blocks drop out while writing." style={{ width: "100%", display: "block" }} /></div>
  </div>
);

const DATASETS = {
  openstack: {
    name: "OpenStack", sub: "Cloud VMs · 208k lines",
    pages: [
      { id: "overview", label: "Overview", el: Overview },
      { id: "format", label: "Log format", el: Format },
      { id: "explore", label: "Explore logs", el: Explore },
      { id: "funnel", label: "Funnel", el: FunnelOpenStack },
      { id: "anomalies", label: "Early anomalies", el: Anomalies },
      { id: "lifecycle", label: "VM lifecycle", el: Lifecycle },
      { id: "quality", label: "Data quality", el: Quality },
      { id: "logs", label: "Log explorer", el: Logs },
      { id: "pipeline", label: "Pipeline", el: Pipeline },
    ],
  },
  hdfs: {
    name: "HDFS", sub: "Storage cluster · 11.2M lines",
    pages: [
      { id: "overview", label: "Overview", el: HOverview },
      { id: "format", label: "Log format", el: Format },
      { id: "explore", label: "Explore logs", el: HExplore },
      { id: "funnel", label: "Funnel", el: FunnelHdfs },
      { id: "anomalies", label: "Failures", el: HAnomalies },
      { id: "nodes", label: "DataNodes", el: HNodes },
      { id: "quality", label: "Data quality", el: HQuality },
      { id: "logs", label: "Log explorer", el: HLogs },
      { id: "pipeline", label: "Pipeline", el: Pipeline },
    ],
  },
};

export default function App() {
  const [route, setRoute] = useState(readRoute);
  useEffect(() => {
    const on = () => { setRoute(readRoute()); window.scrollTo(0, 0); };
    window.addEventListener("popstate", on);
    return () => window.removeEventListener("popstate", on);
  }, []);
  const ds = DATASETS[route.dataset];
  const page = ds.pages.find((p) => p.id === route.page) || ds.pages[0];
  const Page = page.el;
  const isData = route.section === "data";
  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M1 8h3l2-5 4 10 2-5h3" /></svg>
          </div>
          <div className="brand-name">LogPulse</div>
        </div>
        <button className={`nav-item ${route.section === "live" ? "active" : ""}`} onClick={() => navigate("/live")}>Live assistant</button>
        <button className={`nav-item ${route.section === "team" ? "active" : ""}`} onClick={() => navigate("/team")}>How the agents work</button>
        <button className={`nav-item ${route.section === "lab" ? "active" : ""}`} onClick={() => navigate("/lab")}>Model lab</button>
        {!["live", "team", "lab"].includes(route.section) && <div className="nav-label">Dataset</div>}
        {!["live", "team", "lab"].includes(route.section) && <div className="ds">
          {Object.entries(DATASETS).map(([id, d]) => (
            <button key={id} className={id === route.dataset ? "on" : ""} aria-pressed={id === route.dataset} onClick={() => switchDataset(id)}>{d.name}<small>{d.sub}</small></button>
          ))}
        </div>}
        <div className="nav-label">Log analysis</div>
        <button className={`nav-item ${route.section === "agent" ? "active" : ""}`} onClick={() => navigate(`/agent/${route.dataset}`)}>Log analysis agent</button>
        <button className={`nav-item ${route.section === "results" ? "active" : ""}`} onClick={() => navigate(`/results/${route.dataset}`)}>Results and evals</button>
        <div className="nav-label">Data analysis</div>
        <button className={`nav-item ${isData ? "active" : ""}`} onClick={() => navigate(`/data/${route.dataset}/overview`)}>Dataset analysis</button>
        {isData && (
          <div style={{ paddingLeft: 10 }}>
            {ds.pages.map((p) => (
              <button key={p.id} className={`nav-item ${p === page ? "active" : ""}`} onClick={() => go(p.id)}>{p.label}</button>
            ))}
          </div>
        )}
      </aside>
      <main className={`main ${route.section === "live" ? "wide" : ""}`}>{route.section === "live" ? <Live /> : route.section === "team" ? <Team /> : route.section === "lab" ? <Lab /> : isData ? <Page key={route.dataset + page.id} arg={route.arg} dataset={route.dataset} /> : route.section === "results" ? <Results dataset={route.dataset} /> : <Agent key={route.dataset} dataset={route.dataset} />}</main>
    </div>
  );
}
