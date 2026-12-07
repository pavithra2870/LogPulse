"""Step 1: read the data."""
import os
import re

import pandas as pd

from config import UUID


def load(folder):
    """Return (structured log table, set of labelled anomalous VM ids).
    The labels are used ONLY to score the results, never to train or tune."""
    df = pd.read_csv(os.path.join(folder, "structured_logs.csv"), parse_dates=["timestamp"])
    with open(os.path.join(folder, "anomaly_labels.txt")) as f:
        labels = set(re.findall(UUID, f.read()))
    return df, labels
