"""The live detector: plain code and a model, no chat AI.

feed(line)  takes one raw log line and updates memory
tick()      is called every few log-seconds and returns what changed:
              signals   one problem on one block
              anomalies a problem type that is clearly above its usual level

"Usual" was learned from the part of the log before the replay (baseline.json):
  * normally absent problems      -> MIN_COUNT blocks in 5 minutes is unusual
  * normally present problems     -> must beat 99% of past 5-minute periods
"""
import calendar
import time
from collections import Counter, defaultdict, deque

import numpy as np

from backend import config
from backend.data.hdfs_pipeline import classify

from .prepare import KIND, block_id, folder_job

WINDOW = 300          # seconds
MIN_COUNT = config.ALERT_MIN_COUNT
EARLY_S, STALL_S = 60, 210
CLEANUP = config.CLEANUP_DELETES_PER_MIN
CLOSE_AFTER = 900     # an episode ends after 15 quiet minutes

TITLES = {
    "write_error": "Errors while saving data", "stalled_write": "Backup copies missing", "delete_error": "Delete failed, data not found",
    "unexpected_copy": "Extra copies nobody expected", "empty_packet": "Empty data received", "copy_failed": "Copying to another server failed",
    "predicted_failure": "New data likely to fail", "mass_cleanup": "Mass cleanup started",
}


def epoch(b):
    """b'081111 074233' -> seconds (the log's own clock, treated as UTC)"""
    return calendar.timegm((2000 + int(b[0:2]), int(b[2:4]), int(b[4:6]), int(b[7:9]), int(b[9:11]), int(b[11:13]), 0, 0, 0))


def text(sec):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(sec))


class Detector:
    def __init__(self, baseline=None, model=None, threshold=0.5, folder_lookup=None):
        self.baseline = baseline or {}
        self.model, self.threshold = model, threshold
        self.folder_lookup = folder_lookup    # for blocks created before we started reading
        self.now, self._stamp = 0, b""
        self.lines = 0
        self.seen = set()                     # (block, kind) already signalled
        self.window = defaultdict(deque)      # kind -> times of recent signals
        self.new_blocks = deque()             # creation times, last WINDOW seconds
        self.young = {}                       # block -> [first time, counts, copies, time of 3rd copy, creation seen?]
        self.waiting = deque()                # (due, block) for the stall check
        self.copies = Counter()
        self.folder = {}
        self.cleanup = Counter()              # (minute, folder) -> delete requests
        self.deleting = {}                    # folder -> [first, latest delete request of this wave]
        self.cleaned = {}                     # folder -> time its cleanup was announced
        self.signals, self.predicted = [], 0
        self.scored = 0

    # ------------------------------------------------------------ one line
    def feed(self, s):
        if s[:13] != self._stamp:
            self._stamp = s[:13]
            self.now = epoch(self._stamp)
        self.lines += 1
        e = classify(s)
        blk = block_id(s)
        if blk is None:
            return
        y = self.young.get(blk)
        if y is None and e in ("E5", "E22") and blk not in self.folder and self.model is not None:
            y = self.young[blk] = [self.now, np.zeros(30), 0, -1.0, False]
        if y is not None and self.now - y[0] <= EARLY_S and e:
            y[1][int(e[1:])] += 1
            if e == "E9":
                y[2] += 1
                if y[2] == 3:
                    y[3] = float(self.now - y[0])
        if e == "E22":
            if y is not None:
                y[4] = True
            self.folder[blk] = folder_job(s)[0]
            self.new_blocks.append(self.now)
            self.waiting.append((self.now + STALL_S, blk))
            self.copies[blk] += 0
        elif e == "E9":                       # can be logged just before E22, so always count it
            self.copies[blk] += 1
        elif e == "E23":
            f = self.folder.get(blk)
            if f is None and self.folder_lookup:
                f = self.folder[blk] = self.folder_lookup(blk.decode()) or "unknown"
            self.cleanup[(self.now // 60, f)] += 1
            w = self.deleting.get(f)
            if w is None or self.now - w[1] > 300:
                self.deleting[f] = [self.now, self.now]
            else:
                w[1] = self.now
        elif e in KIND:
            part = s.split(b" ", 5)             # date, time, process, level, service:, message
            self._signal(KIND[e], blk, part[5].decode("utf8", "replace").strip()[:300], service=part[4].rstrip(b":").decode())

    def _signal(self, kind, blk, message, score=None, at=None, service=None):
        if (blk, kind) in self.seen:
            return
        self.seen.add((blk, kind))
        at = at or self.now
        self.window[kind].append(at)
        self.signals.append({"t": at, "kind": kind, "block": blk.decode(), "message": message, "score": score, "service": service})

    # ------------------------------------------------------------ every few seconds
    def tick(self):
        now = self.now
        # predict blocks that just turned EARLY_S old
        if self.model is not None:
            due = [b for b, y in self.young.items() if now - y[0] > EARLY_S]
            old = [b for b in due if self.young[b][4]]
            for b in due:                     # an old block being re-copied is not new: never predict it
                if not self.young[b][4]:
                    del self.young[b]
            if old:
                X = np.array([np.append(self.young[b][1][1:], self.young[b][3]) for b in old])
                for b, p in zip(old, self.model.predict_proba(X)[:, 1]):
                    self.scored += 1
                    if p >= self.threshold:
                        self._signal("predicted_failure", b, f"Early model: {p:.0%} chance of failing", float(p), self.young[b][0] + EARLY_S)
                    del self.young[b]
        # blocks without 3 copies in time
        while self.waiting and self.waiting[0][0] <= now:
            due, b = self.waiting.popleft()
            if self.copies.pop(b, 3) < 3:
                self._signal("stalled_write", b, f"No 3 copies {STALL_S} seconds after being created", at=due)
        # keep only the last 5 minutes
        for dq in list(self.window.values()) + [self.new_blocks]:
            while dq and dq[0] < now - WINDOW:
                dq.popleft()

        out, self.signals = self.signals, []
        anomalies = []
        for kind, dq in self.window.items():
            limit = self.limit(kind)
            if len(dq) >= limit:
                anomalies.append({"kind": kind, "count": len(dq), "usual": round(self.usual(kind), 1), "limit": round(limit, 1)})
        # a whole folder being deleted at once
        for (m, folder), n in list(self.cleanup.items()):
            if m < now // 60 - 5:
                del self.cleanup[(m, folder)]
            elif n >= CLEANUP and now - self.cleaned.get(folder, -1e9) > CLOSE_AFTER:
                self.cleaned[folder] = now
                anomalies.append({"kind": "mass_cleanup", "count": n, "usual": 0, "limit": CLEANUP, "folder": folder, "start": self.deleting[folder][0]})
        return out, anomalies

    # ------------------------------------------------------------ what is usual
    def usual(self, kind):
        b = self.baseline.get(kind)
        return b["median_per_1000"] * len(self.new_blocks) / 1000 if b else 0.0

    def limit(self, kind):
        if config.ALERT_AT.get(kind) is not None:
            return config.ALERT_AT[kind]
        b = self.baseline.get(kind)
        if not b or b["median_per_1000"] == 0:
            return MIN_COUNT
        return max(MIN_COUNT, b["p99_per_1000"] * max(len(self.new_blocks), 500) / 1000)

    def levels(self):
        """Current level of every problem type against its usual level (for the dashboard and tools)."""
        kinds = [k for k in TITLES if k != "mass_cleanup"]
        return [{"kind": k, "title": TITLES[k], "last_5_min": len(self.window[k]), "usual": round(self.usual(k), 1),
                 "alert_above": round(self.limit(k), 1), "unusual": len(self.window[k]) >= self.limit(k)} for k in kinds]
