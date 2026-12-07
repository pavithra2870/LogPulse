# LogPulse (Milestone 2)

LogPulse reads OpenStack logs, finds virtual machines (VMs) that behaved abnormally, and writes a finding for each one: what happened, the normal value, the risk level, the log lines that prove it, and a recommended action. It also estimates how early a warning could have been raised.

## How it works

1. **Load** the structured log table and the list of labelled anomalous VMs.
2. **Build features** for each VM (spawn time, build time, duration, longest gap, line count, warnings) and for each minute of traffic.
3. **Detect** with two per-VM detectors, both calibrated on the normal logs only:
   - a slow-spawn rule: robust z-score of the spawn time
   - an Isolation Forest on the per-VM features
4. **Decide**: a VM is an incident when both detectors agree, or when its spawn z-score is 15 or higher. A single weaker signal is treated as a spike.
5. **Warn early**: work out when an alarm would have fired while the VM was still spawning.
6. **Explain**: write each incident as a finding with evidence lines.

A second Isolation Forest scores each minute of traffic. It only adds context to a finding and does not decide whether something is an incident. The labels are used only for scoring, never for training.

## Setup

```bash
pip install pandas numpy scikit-learn
```

## Input data

The data files are not included in this repository. Create a folder named `m2_inputs` in the project root with:

| File | Contents |
|---|---|
| `structured_logs.csv` | One row per log line, with columns `source`, `timestamp`, `service`, `pid`, `level`, `component`, `request_id`, `instance_id`, `content`, `api_time_s`, `spawn_s`, `build_s` |
| `anomaly_labels.txt` | IDs of the VMs known to be anomalous |

`source` is `normal1`, `normal2` or `abnormal`. The normal sources are used to calibrate the detectors and the abnormal one is used for testing.

The code that turns raw `.log` files into `structured_logs.csv` is not part of this repository.

## Run

From the project root:

```bash
python logpulse_m2/main.py m2_inputs --robustness
```

| Option | Default | Meaning |
|---|---|---|
| `--z` | 6.0 | Spawn z-score above which the slow-spawn rule flags a VM |
| `--extreme` | 15.0 | Z-score that raises an incident on its own |
| `--robustness` | off | Also run the feature ablation and held-out normal log checks |
| `--out` | `m2_out` next to the input folder | Where to save results |

`--z` does not change the early warning alarm time, which uses `Z_THRESHOLD` from `config.py`.

## Output

| File | Contents |
|---|---|
| `findings.json`, `findings.csv` | One finding per incident |
| `vm_scores.csv` | Scores and flags for every VM in the abnormal log |
| `windows.csv` | Per-minute traffic scores for the abnormal log |
| `summary.txt` | Baseline, scores, early warning and spike checks |

The `m2_out` folder in this repository holds the results of one run.

## Results

The abnormal log has 197 scored VMs, 4 of them labelled anomalous.

| Method | Caught | False alarms | Precision | Recall | F1 |
|---|---|---|---|---|---|
| Final decision | 4/4 | 1 | 0.80 | 1.00 | 0.89 |
| Slow-spawn rule alone | 4/4 | 1 | 0.80 | 1.00 | 0.89 |
| Per-VM Isolation Forest alone | 4/4 | 3 | 0.57 | 1.00 | 0.73 |

- **Baseline:** median spawn time is 19.7 s (robust standard deviation 0.62 s).
- **Early warning:** an alarm 23.5 s into a spawn would have fired 6.0 to 27.3 s before the four labelled VMs finished spawning. No VM in the normal logs crossed that mark.
- **Held-out normal log:** calibrated on `normal1` and tested on the 1313 VMs of `normal2`, the slow-spawn rule flagged 0, the Isolation Forest 11, and both together 0.
- **Warning spikes:** none of the 137 minutes in the abnormal log showed a warning spike.

### Limitations

- There are only 4 labelled anomalies, so these scores are a weak guide to performance on other data.
- On this data the final decision scores the same as the slow-spawn rule alone.
- Detection depends on timing. With only line and warning counts, the Isolation Forest caught 0 of 4.
- Early warning is calculated from past logs, not measured on a live system.

## Project layout

All code is in `logpulse_m2/`.

| File | Job |
|---|---|
| `main.py` | Command-line entry point |
| `agent.py` | `LogAnalysisAgent`, which runs the steps in order |
| `config.py` | Thresholds and settings |
| `loader.py` | Reads the logs and labels |
| `features.py` | Per-VM and per-minute features |
| `detector_spawn.py` | Slow-spawn rule |
| `detector_iforest.py` | Isolation Forest |
| `agreement.py` | Incident decision and risk level |
| `early_warning.py` | Lead time calculation |
| `error_spikes.py` | Error and warning spike check |
| `evidence.py` | Builds and saves findings |
| `evaluate.py` | Precision, recall and robustness checks |
