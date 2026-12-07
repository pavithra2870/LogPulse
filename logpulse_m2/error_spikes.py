"""Check for error / warning spikes (one of the brief's scenarios: 'errors rising before failure')."""
import numpy as np


def check(df, z_threshold=3.0):
    """Compare warnings per minute in the abnormal log with the normal logs.
    Also count ERROR / CRITICAL lines per log file."""
    d = df.copy()
    d["is_warn"] = d["level"] == "WARNING"
    per_min = lambda x: x[x.is_warn].set_index("timestamp").resample("1min").size()
    normal = per_min(d[d.source != "abnormal"])
    abnormal = per_min(d[d.source == "abnormal"])
    med = float(normal.median())
    sd = max(1.4826 * float(np.median(np.abs(normal - med))), 0.5)
    z = (abnormal - med) / sd
    errors = d[d.level.isin(["ERROR", "CRITICAL"])].groupby("source").size().to_dict()
    w = d[d.is_warn]
    top = (w.content.str.replace(r"\d+(\.\d+)?", "<n>", regex=True).str[:50].value_counts().head(1))
    return {
        "normal_warnings_per_min": med,
        "abnormal_minutes": int(len(abnormal)),
        "abnormal_minutes_with_warning_spike": int((z > z_threshold).sum()),
        "max_warning_z": round(float(z.max()), 1),
        "error_lines_per_source": {s: int(errors.get(s, 0)) for s in sorted(d.source.unique())},
        "most_common_warning": f"{top.index[0]} ({int(top.iloc[0])} lines)" if len(top) else "none",
    }
