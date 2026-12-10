"""A small Transformer on HDFS event sequences, scored like CatBoost and the LSTM.

    python -m backend.models.transformer          (CPU is enough)

  classifier   learns "fail or not" from the events and the pauses between them
  masked       LogBERT style: hides one event at a time and asks the model to guess it from the
               others. Trained on healthy blocks only; a block is odd if some event surprises it.

Same blocks, split and threshold rule as backend/models/lstm.py. The live system does not use this.
"""
import json
import time

import numpy as np
import torch
from catboost import CatBoostClassifier
from torch import nn

from backend import config
from backend.agents.log_analysis.hdfs_prepare import EARLY_S, TRAIN, VALID, best_threshold, early_features
from backend.data.analysis import scores
from backend.models import lstm as L

OUT = config.HDFS_AGENT_OUT
MASK = L.TOKENS            # an extra token meaning "hidden"


class Encoder(nn.Module):
    def __init__(self, outputs, d=64, layers=2, heads=4):
        super().__init__()
        self.event, self.pause = nn.Embedding(L.TOKENS + 1, d, padding_idx=0), nn.Embedding(L.GAPS, d, padding_idx=0)
        self.place = nn.Embedding(L.MAX_FULL, d)
        block = nn.TransformerEncoderLayer(d, heads, 4 * d, dropout=0.1, batch_first=True, norm_first=True)
        self.body = nn.TransformerEncoder(block, layers, norm=nn.LayerNorm(d), enable_nested_tensor=False)
        self.head = nn.Linear(d * 2 if outputs == 1 else d, outputs)

    def states(self, e, g):
        x = self.event(e) + self.pause(g) + self.place(torch.arange(e.shape[1]).unsqueeze(0))
        return self.body(x, src_key_padding_mask=(e == 0))


class Classifier(Encoder):
    def __init__(self):
        super().__init__(1)

    def forward(self, e, g, length):
        h, pad = self.states(e, g), (e == 0).unsqueeze(-1)
        mean = h.masked_fill(pad, 0).sum(1) / length.unsqueeze(1)
        peak = h.masked_fill(pad, -1e9).max(1).values
        return self.head(torch.cat([mean, peak], -1)).squeeze(-1)


class Masked(Encoder):
    def __init__(self):
        super().__init__(L.TOKENS)

    def forward(self, e, g):
        return self.head(self.states(e, g))


def fail_chance(m, e, g, length):
    return torch.sigmoid(m(e, g, length))


def surprise(model, seqs, size=256):
    """For each sequence: the most surprising event, when each one in turn is hidden."""
    model.eval()
    order = np.argsort([len(s) for s in seqs])
    out = np.zeros(len(seqs))
    with torch.no_grad():
        for a in range(0, len(order), size):
            rows = order[a:a + size]
            e, g, length = L.batch([seqs[i] for i in rows])
            worst = torch.zeros(len(rows))
            for p in range(int(length.max()) - 1):             # the last token is the end marker, never hidden
                live = torch.nonzero(length - 1 > p).squeeze(-1)
                hidden = e.clone()
                hidden[live, p] = MASK
                logp = torch.log_softmax(model(hidden, g)[live, p], -1)
                worst[live] = torch.maximum(worst[live], -logp.gather(1, e[live, p].unsqueeze(1)).squeeze(1))
            out[rows] = worst.numpy()
    return out


def masked_for_blocks(model, seqs, rows):
    unique = list({seqs[i] for i in rows})
    value = dict(zip(unique, surprise(model, unique)))
    return np.array([value[seqs[i]] for i in rows])


def classifier(seqs, y, train, valid, test, seed, epochs=30):
    torch.manual_seed(seed)
    np.random.seed(seed)
    unique, n = L.group(seqs, y, train)
    total = n.sum() / len(unique)

    def loss(m, rows):
        e, g, length = L.batch([unique[i] for i in rows])
        z, w = m(e, g, length), torch.from_numpy(n[rows])
        return -(w[:, 1] * nn.functional.logsigmoid(z) + w[:, 0] * nn.functional.logsigmoid(-z)).sum() / (total * len(rows))

    def f1(m):
        s = L.for_blocks(m, seqs, valid, fail_chance)
        return scores(y[valid], s >= best_threshold(s, y[valid]))["f1"]

    m = L.fit(Classifier(), unique, loss, f1, epochs=epochs, lr=2e-3)
    return m, L.result(L.for_blocks(m, seqs, valid, fail_chance), y[valid], L.for_blocks(m, seqs, test, fail_chance), y[test])


def masked(seqs, y, train, valid, test, seed, epochs=30):
    torch.manual_seed(seed)
    np.random.seed(seed)
    unique, n = L.group(seqs, y, [i for i in train if not y[i]])     # healthy blocks only
    w = np.sqrt(n[:, 0])
    w /= w.mean()

    def loss(m, rows):
        e, g, _ = L.batch([unique[i] for i in rows])
        real = (e > 0) & (e < L.END)
        hide = (torch.rand(e.shape) < 0.15) & real
        hide[:, 0] |= hide.sum(1) == 0                                # every sequence hides at least one event
        wrong = nn.functional.cross_entropy(m(e.masked_fill(hide, MASK), g).transpose(1, 2), e, reduction="none") * hide
        return ((wrong.sum(1) / hide.sum(1)) * torch.from_numpy(w[rows])).mean()

    def f1(m):
        s = masked_for_blocks(m, seqs, valid)
        return scores(y[valid], s >= best_threshold(s, y[valid]))["f1"]

    m = L.fit(Masked(), unique, loss, f1, epochs=epochs, lr=2e-3)
    return m, L.result(masked_for_blocks(m, seqs, valid), y[valid], masked_for_blocks(m, seqs, test), y[test])


def main(seeds=(1, 2, 3)):
    t0 = time.time()

    def step(name, m, extra=""):
        print(f"  [{time.time() - t0:6.0f}s] {name:42s} precision {m['precision']:.3f}  recall {m['recall']:.3f}  F1 {m['f1']:.3f}  caught {m['tp']}  false alarms {m['fp']} {extra}", flush=True)

    traces, y = L.load()
    i1, i2 = int(TRAIN * len(y)), int(VALID * len(y))
    train, valid, test = np.arange(i1), np.arange(i1, i2), np.arange(i2, len(y))

    _, E = early_features()
    cb = CatBoostClassifier()
    cb.load_model(str(OUT / "catboost_early.cbm"))
    today, today_flag, _ = L.result(cb.predict_proba(E[valid])[:, 1], y[valid], cb.predict_proba(E[test])[:, 1], y[test])
    step(f"CatBoost, first {EARLY_S}s (in use today)", today)

    report = {"test_blocks": len(test), "test_failed": int(y[test].sum()), "catboost_early": today}
    jobs = [("early", EARLY_S, L.MAX_EARLY, [("classifier", classifier), ("masked", masked)]), ("full", None, L.MAX_FULL, [("classifier", classifier)])]
    for window, seconds, cap, kinds in jobs:
        seqs = L.encode(traces, seconds, cap)
        for name, train_fn in kinds:
            runs = [train_fn(seqs, y, train, valid, test, s) for s in seeds]
            f1s = [r[1][0]["f1"] for r in runs]
            model, (m, flag, cut) = sorted(runs, key=lambda r: r[1][0]["f1"])[len(runs) // 2]      # the middle run
            report[f"{name}_{window}"] = {**m, "f1_runs": [round(v, 4) for v in f1s]}
            step(f"Transformer {name}, {'first %ds' % seconds if seconds else 'whole story'}", m, f"(F1 over {len(seeds)} runs: {min(f1s):.3f} to {max(f1s):.3f})")
            if name == "classifier" and seconds:
                bad = y[test] == 1
                report["early_overlap"] = {"both_caught": int((flag & today_flag & bad).sum()), "only_transformer": int((flag & ~today_flag & bad).sum()),
                                           "only_catboost": int((today_flag & ~flag & bad).sum()), "neither": int((~flag & ~today_flag & bad).sum())}
        (OUT / "transformer.json").write_text(json.dumps(report, indent=1))
    print("  first 60s, failed blocks:", report["early_overlap"])
    print(f"  saved {OUT / 'transformer.json'}")


if __name__ == "__main__":
    main()
