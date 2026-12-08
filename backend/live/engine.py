"""The live engine: plays the HDFS log as if it were happening now, detects, and groups anomalies into incidents.

Labels on everything:   normal    a real problem at its usual level (listed quietly)
                        warning   a known trigger appeared (a mass cleanup)
                        anomaly   clearly above usual: opens an incident, can pause the replay, wakes the agents
"""
import json
import queue
import sqlite3
import threading
import time
from collections import Counter, deque

from backend import config

from . import detector as D
from .prepare import DB

MARGIN, SUSTAIN = config.ALERT_MARGIN, config.ALERT_SUSTAIN_S   # how far, or how long, above its limit an anomaly must be
TICK = 5                         # log-seconds between checks


def level(chance_percent):
    """High / medium / low for something that has not happened yet."""
    return "high" if chance_percent >= 70 else "medium" if chance_percent >= 40 else "low"


def cleanup_risk():
    """How often earlier mass cleanups (within 15 minutes = one) were followed by a burst of delete errors."""
    waves, last = [], None
    for c in json.loads((config.HDFS_AGENT_OUT / "history.json").read_text())["cleanups"]:
        t = time.mktime(time.strptime(c["time"], "%Y-%m-%d %H:%M:%S"))
        if last is None or t - last > 900:
            waves.append(c["delete_errors_next_15_min"] >= D.MIN_COUNT)
        last = t if last is None or t - last > 900 else last
    return level(100 * sum(waves) / len(waves)) if waves else "low"


def connect():
    return sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True, check_same_thread=False)


class Engine:
    def __init__(self):
        self.lock = threading.RLock()
        self.subscribers, self.on_incident = [], None
        self.speed, self.pause_on_alert = 30, True
        self._thread, self._gen = None, 0
        self._assets = None
        self.reset()

    # ------------------------------------------------------------ setup
    def assets(self):
        if self._assets is None:
            from catboost import CatBoostClassifier
            base = json.loads((config.HDFS_AGENT_OUT / "baseline.json").read_text())
            model = CatBoostClassifier()
            model.load_model(str(config.HDFS_AGENT_OUT / "catboost_early.cbm"))
            self._assets = (base, model)
        return self._assets

    def reset(self):
        with self.lock:
            self._gen += 1
            self.status, self.reason = "idle", ""
            self.det, self.file = None, None
            self.signals, self.incidents, self.cleanups, self.feed_items = [], [], [], deque(maxlen=60)
            self.by_kind = {}
            self.recent_lines, self.rate = deque(maxlen=8), deque(maxlen=120)
            self._above, self._pending, self._last_tick, self._last_rate = {}, None, 0, (0, 0)
            self.clock = 0
        self.publish({"type": "reset"})

    def _open(self):
        base, model = self.assets()
        db = connect()
        cache = {}

        def folder(block):
            if block not in cache:
                r = db.execute("select folder from blocks where block=?", (block,)).fetchone()
                cache[block] = r[0] if r else None
                if len(cache) > 200_000:
                    cache.clear()
            return cache.get(block)
        self.folder_of = folder
        self.det = D.Detector(base["kinds"], model, base["early_threshold"], folder)
        self.file = open(config.HDFS_LOG, "rb", buffering=1 << 20)
        self.file.seek(base["start_offset"])
        self._pending = self.file.readline()
        self.clock = self.start_time = D.epoch(self._pending[:13])

    # ------------------------------------------------------------ control
    def start(self):
        with self.lock:
            if self.status == "finished":
                self.reset()
            if self.det is None:
                self._open()
            self.status, self.reason = "running", ""
            if not (self._thread and self._thread.is_alive()):
                self._thread = threading.Thread(target=self._loop, args=(self._gen,), daemon=True)
                self._thread.start()
        self.publish(self.snapshot())

    def pause(self, reason="Paused by you"):
        with self.lock:
            if self.status == "running":
                self.status, self.reason = "paused", reason
        self.publish(self.snapshot())

    def _loop(self, gen):
        last, shown = time.time(), 0
        target = float(self.clock)
        while gen == self._gen and self.status != "finished":
            now = time.time()
            if self.status != "running":
                last, target = now, float(self.clock)
                time.sleep(0.1)
                continue
            target += min(now - last, 0.5) * self.speed
            last = now
            with self.lock:
                if gen != self._gen:
                    return
                self.advance(target)
            if self.status != "running":      # an alert just paused us, or the log ended: tell the page now
                self.publish(self.snapshot())
            target = max(target, float(self.clock)) if self.status == "running" else float(self.clock)
            if now - shown > 0.5:
                shown = now
                self.publish(self.snapshot())
            time.sleep(0.05)
        self.publish(self.snapshot())

    def run_until(self, when):
        """Fast-forward without waiting (tests and evaluations). when = 'YYYY-MM-DD HH:MM:SS'"""
        import calendar
        t = calendar.timegm(time.strptime(when, "%Y-%m-%d %H:%M:%S"))
        with self.lock:
            if self.det is None:
                self._open()
            hold, self.pause_on_alert, self.status = self.pause_on_alert, False, "running"
            self.advance(t)
            self.pause_on_alert, self.status = hold, "paused"

    def skip_to_next(self):
        """Jump ahead to the next new incident."""
        with self.lock:
            if self.det is None:
                self._open()
            n = sum(i["label"] == "anomaly" for i in self.incidents)
            self.status = "running"
            while self.status == "running" and sum(i["label"] == "anomaly" for i in self.incidents) == n and self._pending:
                self.advance(self.clock + 60)
        self.publish(self.snapshot())
        self.start_if_paused_thread()

    def start_if_paused_thread(self):
        if not (self._thread and self._thread.is_alive()):
            self._thread = threading.Thread(target=self._loop, args=(self._gen,), daemon=True)
            self._thread.start()

    # ------------------------------------------------------------ reading
    def advance(self, target):
        s = self._pending
        while s:
            t = D.epoch(s[:13]) if s[:13] != self.det._stamp else self.det.now
            if t > target:
                break
            if t - self._last_tick >= TICK and self._last_tick:
                self.clock = self.det.now
                self._check()
                if self.status != "running":
                    self._pending = s
                    self._last_tick = t
                    return
                self._last_tick = t
            elif not self._last_tick:
                self._last_tick = t
            self.det.feed(s)
            if self.det.lines % 37 == 0:
                self.recent_lines.append(s)
            s = self.file.readline()
        self._pending = s
        self.clock = max(self.clock, int(target)) if s else self.det.now
        if not s and self.status == "running":
            self._check()
            self.status, self.reason = "finished", "End of the log"

    def _check(self):
        sig, anomalies = self.det.tick()
        for x in sig:
            self.signals.append(x)
            self.by_kind.setdefault(x["kind"], []).append(x)
        now = self.det.now
        bucket = now // 60
        if bucket != self._last_rate[0]:
            self.rate.append({"t": D.text(now), "lines": self.det.lines - self._last_rate[1], "problems": sum(x["t"] > now - 60 for x in self.signals[-400:])})
            self._last_rate = (bucket, self.det.lines)
        above = {a["kind"] for a in anomalies}
        for k in list(self._above):
            if k not in above:
                del self._above[k]
        for a in anomalies:
            if a["kind"] == "mass_cleanup":
                self._warning(a)
                continue
            since = self._above.setdefault(a["kind"], now)
            if a["count"] >= MARGIN * a["limit"] or now - since >= SUSTAIN:
                self._anomaly(a)
        for i in self.incidents:
            if i["status"] == "open" and now - i["last"] > D.CLOSE_AFTER:
                i["status"] = "closed"
                self.publish({"type": "incident", "incident": self.public(i)})

    # ------------------------------------------------------------ incidents
    def recent(self, kind, seconds=D.WINDOW):
        return [x for x in self.by_kind.get(kind, []) if x["t"] > self.det.now - seconds]

    def _top_folder(self, kind):
        c = Counter(self.folder_of(x["block"]) for x in self.recent(kind)[-300:])
        return c.most_common(1)[0] if c else (None, 0)

    def _warning(self, a):
        now = self.det.now
        self.cleanups.append({"t": now, "start": a["start"], "folder": a["folder"], "requests_per_min": a["count"]})
        for i in self.incidents:                # same cleanup wave -> same item
            if i["status"] == "open" and i["cleanups"] and now - i["cleanups"][-1]["t"] < 600:
                i["cleanups"].append(self.cleanups[-1])
                return
        self._new("warning", "Mass cleanup started", a, cleanups=[self.cleanups[-1]])

    def _anomaly(self, a):
        now, kind = self.det.now, a["kind"]
        target = None
        mine = {x["block"] for x in self.recent(kind)}
        folder, n = self._top_folder(kind)
        for i in reversed(self.incidents):
            if i["status"] != "open":
                continue
            if kind in i["kinds"]:
                target = i
                break
            if kind == "delete_error" and any(c["folder"] == folder for c in i["cleanups"]):
                target = i
                break
            blocks = {x["block"] for k in i["kinds"] for x in self.recent(k, 1800)}
            if mine and len(mine & blocks) / len(mine) >= 0.2:
                target = i
                break
        if target is None:
            target = self._new("anomaly", D.TITLES[kind], a)
        k = target["kinds"].get(kind)
        doubled = k and a["count"] >= 4 * k["told"]
        if k is None:
            target["kinds"][kind] = {"first": now, "last": now, "peak": a["count"], "usual": a["usual"], "limit": a["limit"], "told": a["count"]}
        else:
            k.update(last=now, peak=max(k["peak"], a["count"]))
        target["last"] = now
        upgraded = target["label"] == "warning"
        if upgraded:
            target.update(label="anomaly", title=f"{D.TITLES[kind]} after a mass cleanup")
        target["severity"] = "high" if max(v["peak"] / max(v["limit"], 1) for v in target["kinds"].values()) >= 3 else "medium"
        if doubled:
            target["kinds"][kind]["told"] = a["count"]
        if target.pop("fresh", False) or upgraded:
            self._announce(target, "opened")
        elif k is None or doubled:
            self._announce(target, "grew")

    def _new(self, label, title, a, cleanups=()):
        i = {"id": f"INC-{len(self.incidents) + 1}", "label": label, "title": title, "opened": self.det.now, "last": self.det.now, "status": "open",
             "severity": cleanup_risk() if label == "warning" else "medium", "kinds": {}, "cleanups": list(cleanups), "fresh": label == "anomaly", "decisions": []}
        self.incidents.append(i)
        if label == "warning":
            self._announce(i, "warning")
        return i

    def _announce(self, i, what):
        self.publish({"type": "incident", "incident": self.public(i), "what": what})
        if what == "opened" and self.pause_on_alert and self.status == "running":
            self.status, self.reason = "paused", f"Paused for {i['id']}: {i['title']}"
        if self.on_incident:
            self.on_incident(i["id"], what, self.det.now)

    def incident(self, iid):
        return next((i for i in self.incidents if i["id"].lower() == str(iid).lower()), None)

    def incident_signals(self, i, as_of):
        lo = i["opened"] - D.WINDOW
        hi = min(as_of, i["last"] + D.WINDOW)
        return {k: [x for x in self.by_kind.get(k, []) if lo <= x["t"] <= hi] for k in i["kinds"] if i["kinds"][k]["first"] <= as_of}

    def public(self, i):
        sig = self.incident_signals(i, self.det.now)
        return {"id": i["id"], "label": i["label"], "title": i["title"], "severity": i["severity"], "status": i["status"],
                "opened": D.text(i["opened"]), "last": D.text(i["last"]), "pieces": len({x["block"] for v in sig.values() for x in v}),
                "kinds": [{"kind": k, "title": D.TITLES[k], "peak": v["peak"], "usual": v["usual"], "limit": v["limit"], "since": D.text(v["first"])} for k, v in i["kinds"].items()],
                "cleanups": [{"time": D.text(c["t"]), "folder": c["folder"]} for c in i["cleanups"]], "decisions": i["decisions"]}

    # ------------------------------------------------------------ talking to the dashboard
    def snapshot(self):
        with self.lock:
            d = self.det
            return {"type": "state", "status": self.status, "reason": self.reason, "speed": self.speed, "pause_on_alert": self.pause_on_alert,
                    "clock": D.text(self.clock) if self.clock else None, "lines": d.lines if d else 0, "scored": d.scored if d else 0,
                    "levels": d.levels() if d else [], "incidents": [self.public(i) for i in self.incidents] if d else [],
                    "rate": list(self.rate)[-90:], "recent": [s.decode("utf8", "replace").strip()[:170] for s in self.recent_lines]}

    def publish(self, event):
        for q in list(self.subscribers):
            try:
                q.put_nowait(event)
            except queue.Full:
                pass

    def subscribe(self):
        q = queue.Queue(maxsize=500)
        self.subscribers.append(q)
        return q


ENGINE = Engine()
