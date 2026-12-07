import { useEffect, useState } from "react";

const cache = {};

export function fetchJSON(url) {
  if (!cache[url]) {
    cache[url] = fetch(url).then(async (r) => {
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `${r.status} ${r.statusText}`);
      return r.json();
    });
    cache[url].catch(() => delete cache[url]);
  }
  return cache[url];
}

/** Load one or more pipeline sections: const [data, err] = useSections("overview", "insights") */
export function useSections(...names) {
  const key = names.join(",");
  const [state, setState] = useState({ data: null, err: null });
  useEffect(() => {
    let alive = true;
    Promise.all(names.map((n) => fetchJSON(`/api/section/${n}`)))
      .then((res) => alive && setState({ data: Object.fromEntries(names.map((n, i) => [n, res[i]])), err: null }))
      .catch((e) => alive && setState({ data: null, err: e.message }));
    return () => { alive = false; };
  }, [key]);
  return [state.data, state.err];
}

export function useFetch(url) {
  const [state, setState] = useState({ data: null, err: null, loading: !!url });
  useEffect(() => {
    if (!url) return;
    let alive = true;
    setState((s) => ({ ...s, loading: true }));
    fetch(url)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`${r.status}`))))
      .then((d) => alive && setState({ data: d, err: null, loading: false }))
      .catch((e) => alive && setState({ data: null, err: e.message, loading: false }));
    return () => { alive = false; };
  }, [url]);
  return state;
}
