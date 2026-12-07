// Routes look like  #/<dataset>/<page>/<arg>
export const DEFAULT_DATASET = "openstack";
const parts = () => window.location.hash.replace(/^#\/?/, "").split("/");

export function readRoute() {
  const [dataset, page, ...rest] = parts();
  return { dataset: dataset === "hdfs" ? "hdfs" : DEFAULT_DATASET, page: page || "overview", arg: rest.join("/") };
}
export const go = (page, arg) => { window.location.hash = `/${readRoute().dataset}/${page}${arg ? `/${arg}` : ""}`; };
export const switchDataset = (d) => { window.location.hash = `/${d}/overview`; };
