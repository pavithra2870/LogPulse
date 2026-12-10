"""LSTM on HDFS event sequences, compared with the models the project already uses.

    python -m backend.models.lstm          (CPU is enough)

Same blocks, same split (first 60% train, next 20% pick the threshold, last 20% test) and the
same threshold rule as the CatBoost models, so the numbers compare directly.

  classifier   learns "fail or not" from the order of events and the pauses between them
  next event   DeepLog style: learns what a healthy block logs next, and flags surprises.
               It never sees a failed block in training.

Nothing here is used by the live system.
"""
import csv
import json
import time

import numpy as np
import pandas as pd
import torch
from catboost import CatBoostClassifier
from torch import nn

from backend import config
from backend.agents.log_analysis.hdfs_prepare import EARLY_S, TRAIN, VALID, best_threshold, early_features
from backend.data.analysis import scores

OUT = config.HDFS_AGENT_OUT
END = 30                     # events are 1..29; 30 marks "end of what we have seen"
TOKENS, GAPS = 31, 9         # 0 is padding
MAX_EARLY, MAX_FULL = 64, 128


def load():
    """Every block's events and seconds since its first line, in the same order as blocks.parquet."""
    csv.field_size_limit(10 ** 8)
    ids, traces = [], []
    with open(config.HDFS_PREPROCESSED / "Event_traces.csv", newline="") as fh:
        for r in csv.DictReader(fh):
            e = [int(x.strip()[1:]) for x in r["Features"].strip("[]").split(",")]
            g = r["TimeInterval"].strip("[]")
            t = np.concatenate([[0.0], np.cumsum([float(x) for x in g.split(",")])]) if g else np.zeros(1)
            n = min(len(e), len(t))
            ids.append(r["BlockId"])
            traces.append((e[:n], t[:n]))
    b = pd.read_parquet(config.HDFS_BLOCKS, columns=["BlockId", "Label"])
    assert ids == b["BlockId"].tolist(), "block order differs between the two files"
    return traces, b["Label"].eq("Fail").to_numpy().astype(int)


def bucket(seconds):
    """Pause length on a log scale: 0 s -> 1, 1 s -> 2, 2-3 s -> 3 ... 64 s or more -> 8."""
    return 1 + min(7, int(seconds).bit_length()) if seconds > 0 else 1


def encode(traces, seconds=None, cap=MAX_FULL):
    """Each block as a tuple of (event, pause) pairs. seconds = only what was logged by then."""
    out = []
    for e, t in traces:
        k = len(e) if seconds is None else int((t <= seconds).sum())
        k = min(k, cap - 1)
        last = t[k - 1] if k else 0.0
        seq = [(e[i], bucket(t[i] - t[i - 1]) if i else 1) for i in range(k)]
        seq.append((END, bucket((seconds - last) if seconds is not None else 0)))
        out.append(tuple(seq))
    return out


def group(seqs, y, rows):
    """Identical sequences are trained once, weighted by how often they occur."""
    seen = {}
    for i in rows:
        seen.setdefault(seqs[i], [0, 0])[y[i]] += 1
    return list(seen), np.array(list(seen.values()), np.float32)


def batch(seqs):
    n = max(len(s) for s in seqs)
    e, g = np.zeros((len(seqs), n), np.int64), np.zeros((len(seqs), n), np.int64)
    for i, s in enumerate(seqs):
        for j, (event, pause) in enumerate(s):
            e[i, j], g[i, j] = event, pause
    return torch.from_numpy(e), torch.from_numpy(g), torch.tensor([len(s) for s in seqs])


class Net(nn.Module):
    def __init__(self, outputs, hidden=64):
        super().__init__()
        self.event, self.pause = nn.Embedding(TOKENS, 16, padding_idx=0), nn.Embedding(GAPS, 4, padding_idx=0)
        self.lstm = nn.LSTM(20, hidden, batch_first=True)
        self.head = nn.Linear(hidden * 2 if outputs == 1 else hidden, outputs)

    def states(self, e, g):
        return self.lstm(torch.cat([self.event(e), self.pause(g)], -1))[0]


class Classifier(Net):
    def __init__(self):
        super().__init__(1)

    def forward(self, e, g, length):
        h = self.states(e, g)
        last = h[torch.arange(len(e)), length - 1]
        peak = h.masked_fill((e == 0).unsqueeze(-1), -1e9).max(1).values
        return self.head(torch.cat([last, peak], -1)).squeeze(-1)


class NextEvent(Net):
    def __init__(self):
        super().__init__(TOKENS)

    def forward(self, e, g):
        """-log(probability) of each event, given the ones before it."""
        h = self.states(e, g)
        loss = nn.functional.cross_entropy(self.head(h[:, :-1]).transpose(1, 2), e[:, 1:], reduction="none")
        return loss * (e[:, 1:] != 0)


def run(model, seqs, fn, size=512):
    model.eval()
    order = np.argsort([len(s) for s in seqs])
    out = np.zeros(len(seqs))
    with torch.no_grad():
        for a in range(0, len(order), size):
            rows = order[a:a + size]
            out[rows] = fn(model, *batch([seqs[i] for i in rows])).numpy()
    return out


def for_blocks(model, seqs, rows, fn):
    """Score each distinct sequence once, then hand the score to every block that has it."""
    unique = list({seqs[i] for i in rows})
    value = dict(zip(unique, run(model, unique, fn)))
    return np.array([value[seqs[i]] for i in rows])


def fail_chance(m, e, g, length):
    return torch.sigmoid(m(e, g, length))


def surprise(m, e, g, length):
    return m(e, g).max(1).values          # the single most unexpected event


def fit(model, seqs, loss_fn, validate, epochs, size=128, patience=6, lr=5e-3):
    """Train, and keep the weights that did best on the validation blocks."""
    opt = torch.optim.Adam(model.parameters(), lr=lr)
    best, keep, waited = -1.0, None, 0
    order = np.argsort([len(s) for s in seqs], kind="stable")
    batches = [order[a:a + size] for a in range(0, len(order), size)]
    for _ in range(epochs):
        model.train()
        for i in np.random.permutation(len(batches)):
            opt.zero_grad()
            loss_fn(model, batches[i]).backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
        value = validate(model)
        if value > best + 1e-4:
            best, keep, waited = value, {k: v.clone() for k, v in model.state_dict().items()}, 0
        else:
            waited += 1
            if waited >= patience:
                break
    model.load_state_dict(keep)
    return model


def result(valid_score, y_valid, test_score, y_test):
    cut = best_threshold(valid_score, y_valid)
    flag = test_score >= cut
    return scores(y_test, flag), flag, float(cut)


def classifier(seqs, y, train, valid, test, seed):
    torch.manual_seed(seed)
    np.random.seed(seed)
    unique, n = group(seqs, y, train)
    total = n.sum() / len(unique)

    def loss(m, rows):
        e, g, length = batch([unique[i] for i in rows])
        z = m(e, g, length)
        w = torch.from_numpy(n[rows])
        return -(w[:, 1] * nn.functional.logsigmoid(z) + w[:, 0] * nn.functional.logsigmoid(-z)).sum() / (total * len(rows))

    def f1(m):
        s = for_blocks(m, seqs, valid, fail_chance)
        return scores(y[valid], s >= best_threshold(s, y[valid]))["f1"]

    m = fit(Classifier(), unique, loss, f1, epochs=40)
    return m, result(for_blocks(m, seqs, valid, fail_chance), y[valid], for_blocks(m, seqs, test, fail_chance), y[test])


def next_event(seqs, y, train, valid, test, seed):
    torch.manual_seed(seed)
    np.random.seed(seed)
    unique, n = group(seqs, y, [i for i in train if not y[i]])      # healthy blocks only
    w = np.sqrt(n[:, 0])                                            # so rare healthy orders still count
    w /= w.mean()

    def loss(m, rows):
        e, g, _ = batch([unique[i] for i in rows])
        per = m(e, g).sum(1) / (e[:, 1:] != 0).sum(1).clamp(min=1)
        return (per * torch.from_numpy(w[rows])).mean()

    def f1(m):
        s = for_blocks(m, seqs, valid, surprise)
        return scores(y[valid], s >= best_threshold(s, y[valid]))["f1"]

    m = fit(NextEvent(), unique, loss, f1, epochs=40)
    return m, result(for_blocks(m, seqs, valid, surprise), y[valid], for_blocks(m, seqs, test, surprise), y[test])


def main(seeds=(1, 2, 3)):
    t0 = time.time()

    def step(name, m, extra=""):
        print(f"  [{time.time() - t0:6.0f}s] {name:40s} precision {m['precision']:.3f}  recall {m['recall']:.3f}  F1 {m['f1']:.3f}  caught {m['tp']}  false alarms {m['fp']} {extra}", flush=True)

    traces, y = load()
    i1, i2 = int(TRAIN * len(y)), int(VALID * len(y))
    train, valid, test = np.arange(i1), np.arange(i1, i2), np.arange(i2, len(y))

    # the model the live system uses today, scored the same way
    _, E = early_features()
    cb = CatBoostClassifier()
    cb.load_model(str(OUT / "catboost_early.cbm"))
    today, today_flag, _ = result(cb.predict_proba(E[valid])[:, 1], y[valid], cb.predict_proba(E[test])[:, 1], y[test])
    step(f"CatBoost, first {EARLY_S}s (in use today)", today)

    report = {"test_blocks": len(test), "test_failed": int(y[test].sum()), "early_seconds": EARLY_S, "catboost_early": today}
    for window, seconds, cap in [("early", EARLY_S, MAX_EARLY), ("full", None, MAX_FULL)]:
        seqs = encode(traces, seconds, cap)
        for name, train_fn in [("classifier", classifier), ("next_event", next_event)]:
            runs = [train_fn(seqs, y, train, valid, test, s) for s in seeds]
            f1s = [r[1][0]["f1"] for r in runs]
            model, (m, flag, cut) = sorted(runs, key=lambda r: r[1][0]["f1"])[len(runs) // 2]      # the middle run, not the luckiest
            report[f"{name}_{window}"] = {**m, "f1_runs": [round(v, 4) for v in f1s]}
            step(f"LSTM {name.replace('_', ' ')}, {'first %ds' % seconds if seconds else 'whole story'}", m, f"(F1 over {len(seeds)} runs: {min(f1s):.3f} to {max(f1s):.3f})")
            if name == "classifier" and seconds:
                torch.save({"state": model.state_dict(), "threshold": cut}, OUT / "lstm_early.pt")
                bad = y[test] == 1
                report["early_overlap"] = {
                    "both_caught": int((flag & today_flag & bad).sum()), "only_lstm": int((flag & ~today_flag & bad).sum()),
                    "only_catboost": int((today_flag & ~flag & bad).sum()), "neither": int((~flag & ~today_flag & bad).sum()),
                    "either_flags": scores(y[test], flag | today_flag), "both_flag": scores(y[test], flag & today_flag)}

    print("  first 60s, failed blocks:", {k: v for k, v in report["early_overlap"].items() if isinstance(v, int)})
    step("either model flags it", report["early_overlap"]["either_flags"])
    step("both models flag it", report["early_overlap"]["both_flag"])
    (OUT / "lstm.json").write_text(json.dumps(report, indent=1))
    print(f"  saved {OUT / 'lstm.json'}")


if __name__ == "__main__":
    main()
