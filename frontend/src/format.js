export const int = (n) => (n == null ? "–" : Math.round(n).toLocaleString("en-US"));
export const pct = (n, d = 1) => (n == null ? "–" : `${(n * 100).toFixed(d)}%`);
export const sec = (n, d = 1) => (n == null ? "–" : `${n.toFixed(d)}s`);
export const ms = (n) => (n == null ? "–" : n < 1 ? `${Math.round(n * 1000)} ms` : `${n.toFixed(2)} s`);
export const compact = (n) =>
  n == null ? "–" : n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${(n / 1e3).toFixed(n >= 1e4 ? 0 : 1)}k` : `${Math.round(n)}`;

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const toDate = (s) => (typeof s === "number" ? new Date(s) : new Date(String(s).replace(" ", "T")));
export const dt = (s) => {
  if (!s) return "–";
  const d = toDate(s);
  return `${d.getDate()} ${MONTHS[d.getMonth()]} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};
export const hhmm = (s) => {
  const d = toDate(s);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};
export const hhmmss = (s) => String(s).slice(11, 23);
export const ts = (s) => toDate(s).getTime();

export const RUN_LABEL = { normal1: "Normal run 1", normal2: "Normal run 2", abnormal: "Failure-injection run" };
export const shortId = (id) => (id ? id.slice(0, 8) : "–");
