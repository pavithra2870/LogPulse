"""Scoring and robustness checks (from logpulse_m2), run on the agent's own detectors.

    python -m backend.agents.log_analysis.evaluate

Labels are used only here, to score. Nothing in the agent is trained or tuned on them.
"""
import numpy as np
from sklearn.ensemble import IsolationForest

from backend.data import parse
from backend.data.analysis import scores

from . import config, graph, vm_checks


def forest_flags(train, test, features):
    model = IsolationForest(n_estimators=config.IF_TREES, random_state=config.SEED).fit(train[features])
    cut = np.quantile(model.decision_function(train[features]), config.IF_QUANTILE)
    return model.decision_function(test[features]) < cut


def line(name, y, pred):
    s = scores(y, pred)
    print(f"  {name:42s} caught {s['tp']}/{s['tp'] + s['fn']}  false alarms {s['fp']:3d}  precision {s['precision']:.2f}  recall {s['recall']:.2f}  F1 {s['f1']:.2f}")


def main():
    df = graph.logs()
    vm = vm_checks.vm_table(df)
    base = vm_checks.baselines(vm)
    complete = vm.dropna(subset=["spawn_s", "build_s"])
    train = complete[complete["source"].isin(config.NORMAL)]
    test = complete[complete["source"] == "abnormal"]
    y = test["instance_id"].isin(parse.load_labels()).to_numpy()
    z = ((test["spawn_s"] - base["spawn_median"]) / base["spawn_sd"]).to_numpy()
    rule, forest = z > config.Z_SLOW, forest_flags(train, test, config.VM_FEATURES)

    print(f"Failure run: {len(test)} VMs, {y.sum()} labelled failures")
    line("Final decision (agree, or extreme)", y, (rule & forest) | (z >= config.Z_EXTREME))
    line("Slow-start rule alone", y, rule)
    line("Isolation Forest alone", y, forest)

    print("\nWhich features does the Isolation Forest need?")
    for name, features in [("all features", config.VM_FEATURES),
                           ("no spawn/build time", ["duration", "max_gap", "vm_lines", "vm_warnings"]),
                           ("no timing at all", ["vm_lines", "vm_warnings"])]:
        line(name, y, forest_flags(train, test, features))

    # learn normal from normal1 only, then count false alarms on normal2 (no injected failures)
    n1, n2 = complete[complete["source"] == "normal1"], complete[complete["source"] == "normal2"]
    b1 = vm_checks.baselines(vm[vm["source"] == "normal1"])
    r2 = ((n2["spawn_s"] - b1["spawn_median"]) / b1["spawn_sd"] > config.Z_SLOW).to_numpy()
    f2 = forest_flags(n1, n2, config.VM_FEATURES)
    live = vm_checks.live_alarms(vm[vm["source"] == "normal2"], b1, df.loc[df["source"] == "normal2", "timestamp"].max())
    print(f"\nHeld-out normal run 2 ({len(n2)} VMs), learned from normal run 1:")
    print(f"  slow-start rule {r2.sum()}, Isolation Forest {f2.sum()}, both agree {(r2 & f2).sum()}, live alarms {len(live)}")


if __name__ == "__main__":
    main()
