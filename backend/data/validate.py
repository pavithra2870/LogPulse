"""Double-check the cleaned data before anyone uses it.
Every check returns: name, expected, actual, status (pass / warn / fail), why it matters."""
import pandas as pd

from . import config


def _check(name, expected, actual, ok, why, warn_only=False):
    status = "pass" if ok else ("warn" if warn_only else "fail")
    return {"check": name, "expected": str(expected), "actual": str(actual), "status": status, "why": why}


def run_checks(df, unparsed, sessions, strict_labels):
    out = []
    out.append(_check("Total log lines", f"{config.EXPECTED_TOTAL_LINES:,}", f"{len(df) + len(unparsed):,}",
                      len(df) + len(unparsed) == config.EXPECTED_TOTAL_LINES,
                      "Matches the line count loghub publishes for OpenStack, so nothing was lost on load."))
    for src, n in config.EXPECTED_LINES.items():
        got = int((df["source"] == src).sum())
        out.append(_check(f"Lines in {config.RAW_FILES[src]}", f"{n:,}", f"{got:,}", got == n,
                          "Each raw file was read completely."))
    out.append(_check("Lines that failed to parse", 0, len(unparsed), len(unparsed) == 0,
                      "Every line was split into time / level / service / message."))
    for col in ["timestamp", "level", "service", "component", "template_id"]:
        nulls = int(df[col].isna().sum())
        out.append(_check(f"Empty values in '{col}'", 0, nulls, nulls == 0, "Key columns must always be filled."))

    cov = df["template_origin"].eq("loghub").mean()
    out.append(_check("Lines matched to loghub's 43 expert templates", "> 99%", f"{cov:.3%}", cov > 0.99,
                      "Almost every line maps to a known, human-checked event type."))
    n_auto = int(df["template_origin"].eq("auto").sum())
    out.append(_check("Lines needing an automatic template", "small", f"{n_auto} lines, {df.loc[df.template_origin.eq('auto'), 'template_id'].nunique()} templates",
                      n_auto < 100, "Rare messages loghub's sample never saw (mostly errors) - kept, not dropped.", warn_only=True))

    # agreement with loghub's own parsed 2k sample (first 2,000 lines of normal1)
    ref = pd.read_csv(config.LOGHUB_2K_STRUCTURED)
    ours = df[df["source"].eq("normal1")].sort_values("line_no").head(len(ref))
    same_time = (ours["timestamp"].dt.strftime("%H:%M:%S.%f").str[:-3].values == ref["Time"].values).mean()
    agree = (ours["template_id"].values == ref["EventId"].values).mean()
    out.append(_check("Template IDs agree with loghub's parsed 2k sample", "100%", f"{agree:.2%} (time alignment {same_time:.0%})",
                      agree > 0.999 and same_time == 1.0,
                      "Our parser gives the same event IDs as loghub's reference file."))

    for src in config.RAW_FILES:
        t = df[df["source"].eq(src)].sort_values("line_no")["timestamp"]
        back = int((t.diff().dt.total_seconds() < 0).sum())
        worst = float(-(t.diff().dt.total_seconds().min()))
        out.append(_check(f"Time order in {src}", "lines in time order", f"{back} lines step back (max {max(worst, 0):.1f}s)",
                          back == 0, "Raw files interleave nova-api and nova-compute; small steps back are expected. We always sort by time.",
                          warn_only=True))

    dup = int(df.duplicated(subset=["raw"]).sum())
    out.append(_check("Exact duplicate lines", 0, dup, dup == 0,
                      "Duplicates would inflate counts.", warn_only=True))

    n_norm = sessions[sessions["source"].isin(["normal1", "normal2"])].shape[0]
    n_abn = int(sessions["source"].eq("abnormal").sum())
    out.append(_check("VM instances (normal runs / abnormal run)", "1,871 / 198 (AIT benchmark split)", f"{n_norm:,} / {n_abn}",
                      n_norm == 1871 and n_abn == 198, "Same VM counts as the published AIT train/test files."))
    found = sorted(set(strict_labels) & set(sessions.loc[sessions["source"].eq("abnormal"), "instance_id"]))
    out.append(_check("Labelled faulty VMs found in abnormal run", f"{len(strict_labels)}", f"{len(found)}",
                      len(found) == len(strict_labels), "All ground-truth failures are present in the data."))
    complete = sessions["complete_lifecycle"].mean()
    out.append(_check("VMs with a full lifecycle (built and destroyed)", "> 95%", f"{complete:.1%}", complete > 0.95,
                      "Incomplete VMs are cut off at file edges; they are kept but flagged.", warn_only=True))
    return out
