// Routes:  /live                         the live assistant (default)
//          /agent/<dataset>              Agent 1: log analysis
//          /data/<dataset>/<page>/<arg>  Milestone 1 dataset analysis
export const DEFAULT_DATASET = "openstack";

export function readRoute() {
  const [section, dataset, page, ...rest] = window.location.pathname.replace(/^\//, "").split("/");
  return {
    section: ["data", "results", "agent", "team", "lab"].includes(section) ? section : "live",
    dataset: dataset === "hdfs" ? "hdfs" : DEFAULT_DATASET,
    page: page || "overview",
    arg: decodeURIComponent(rest.join("/")),
  };
}

export function navigate(path) {
  window.history.pushState({}, "", path);
  window.dispatchEvent(new PopStateEvent("popstate"));
}
export const go = (page, arg) => navigate(`/data/${readRoute().dataset}/${page}${arg ? `/${encodeURIComponent(arg)}` : ""}`);
export const switchDataset = (d) => navigate(readRoute().section === "data" ? `/data/${d}/overview` : `/${readRoute().section}/${d}`);
