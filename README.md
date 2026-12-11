# LogPulse

AI agents that read logs, spot unusual behaviour, warn early and suggest what to do.

**Write-up:** https://pavithra2870.github.io/LogPulse/

![Live assistant: an incident the system opened by itself, with each agent's findings](screenshots/live-assistant.png)

## About

**The problem:** systems write millions of log lines, and engineers usually read them only after something breaks.

**What LogPulse does:** it watches the logs, tells apart everyday errors from real anomalies, warns before failures where it can, and explains each one with proof from the logs.

- **Detects** unusual behaviour by comparing with the system's own history
- **Predicts** which new data will likely fail from its first 60 seconds, and how many problems to expect in the next 5 minutes
- **Connects** related events, and keeps a link only if it passes a statistical check
- **Recommends** actions from editable runbooks, and remembers what you rejected
- **Chats** with you about any of it, and starts the conversation itself when something is wrong

Code and models find the problems. The AI decides who investigates and puts it into plain English.

**Data:** public logs from [loghub](https://github.com/logpai/loghub): OpenStack (a cloud that runs virtual machines) and HDFS (a storage system that keeps 3 copies of every file piece).

**Built with:** Python, LangGraph, LangChain, Groq, CatBoost, PyTorch, FastAPI, React.

Started at a Bosch hackathon: *LogPulse, Predictive Incident Intelligence*.

## Multi-agent assistant

- HDFS logs are replayed as if live.
- The detector (rules + early CatBoost model) labels problems **normal** or **anomaly**.
- An anomaly opens an incident and wakes the **supervisor** by itself. You can also ask anytime.

| Agent | Answers | How |
|---|---|---|
| Log analysis | What happened? | counts against the usual level, log search |
| Correlation | What is connected? | shared pieces or folder, order in time, lift and a binomial test |
| Prediction | What is next? | early failure model, 5-minute forecast with a range |
| Recommendation | What should we do? | runbooks, ranked, with your past decisions |

![A supervisor and four agents, each with its own tools](figures/agent-team.svg)

**On screen**
- **Live assistant:** the replay, incidents, chat, and an **evidence graph** per incident
- **How the agents work:** the test results
- **Model lab:** every model tried, side by side
- **Dataset analysis:** dashboards for both datasets

## Screenshots

| How the agents work | Model lab |
|---|---|
| ![Agent diagram and test results](screenshots/agents.png) | ![Model comparisons](screenshots/model-lab.png) |

| Data analysis: overview | Data analysis: activity and clustered phases |
|---|---|
| ![HDFS key findings](screenshots/data-overview.png) | ![Timeline with phases found by clustering](screenshots/data-explore.png) |

## Highlights

**What the agents found by themselves**
- When a job's folder is mass deleted, "delete failed" errors follow. 98% of them come from that folder (4 of 4 times in the replay).
- In the first burst, 45% of failed pieces had been copied again, against 2% of healthy ones. This does not hold for every cleanup.
- Sometimes the right advice is **do nothing**: all 536 pieces in one incident were being deleted anyway, so no wanted data was at risk.

**What makes the agents trustworthy**
- **Not an AI wrapper:** with the AI switched off, all findings and actions still appear.
- **Checked answers:** every number, time, server and folder must come from a tool.
- **No peeking:** agents see logs only up to the replay clock.
- **Private:** server addresses are replaced with stand-ins before text goes to the AI.
- **Honest:** they say "likely", not "caused", and say when something can't be predicted.
- **Predicts live:** the early model's live predictions match the offline test exactly (1,452 of 1,452).

## Results

**Precision:** of what we flagged, how much really failed. **Recall:** of all real failures, how many we flagged.

### What we found in the data

| OpenStack (207,820 lines) | HDFS (11,175,629 lines) |
|---|---|
| Failure run has 0 error lines | 98% of warnings are one harmless message |
| Failed VMs are slow: 22 to 44 s to start, normal is 13.1 s | 16,838 of 575,061 file pieces failed (2.9%) |
| Only 4 of 198 "abnormal" VMs really failed | 4 of 203 servers: 10-22% of writes linked to failures, average 2.7% |
| Cloud went quiet for 5.6 hours after a login failure | Biggest spike (644,359 lines in 10 min) was harmless cleanup |

**Clustering (k-means, no labels)** on HDFS:
- 10-minute windows fall into 3 phases: writing, serving reads, cleaning up.
- Failed pieces fall into 15 groups. They agree with the dataset's failure types at 0.81 (1.0 = identical); our 6 hand-written patterns score 0.86, so the patterns stay and clustering shows where one pattern hides several kinds.

![How raw logs become findings](figures/pipeline.svg)

### Will a piece fail? (115,013 unseen pieces, 1,679 failed)

| Model, judged after 60 seconds | Precision | Recall | F1 |
|---|---|---|---|
| **CatBoost (used live)** | 95.3% | 82.4% | 0.884 |
| LSTM | 95.3% | 82.8% | 0.886 |
| Transformer | 95.3% | 82.7% | 0.886 |
| LSTM next event, trained on healthy pieces only | 94.9% | 82.6% | 0.883 |

All tie. Most missed failures only happen later, when the piece is deleted, so the first 60 seconds can't show them. The simplest model stays.

| Model, judged on the whole story | F1 |
|---|---|
| CatBoost | 0.978 |
| LSTM | 0.976 |
| Transformer (3 runs: 0.949 to 0.992) | 0.988 |
| Isolation Forest (healthy pieces only) | 0.679 |

Calling everything healthy scores 98.5% accuracy, so we don't quote accuracy.

### How many problems in the next 5 minutes? (typical error, lower is better)

| Guess "no change" | Similar past moments | Hawkes style | Chronos | **CatBoost (used live)** |
|---|---|---|---|---|
| 9.0 | 8.9 | 9.1 | 8.6 | **7.8** |

Ranges use conformal prediction. The live "9 in 10" range held 89% of the time.

### Tried and not used
- **Surroundings of a piece** (its servers, job, folder): no gain.
- **Scoring pieces when a cleanup starts:** the model did worse than a one-line rule.
- **Change-point detection:** warned about 2.5 minutes early for one problem type only, and 6 of 14 flags led to nothing.
- **Finding failed pieces with no labels (PCA):** results swung widely with one setting and broke down on newer logs.

### Log analysis agent

| | OpenStack | HDFS |
|---|---|---|
| Precision / recall / F1 | 80% / 100% / 0.89 | 93.8% / 97.2% / 0.955 |
| Alerts | 1 incident (4 of 4 failures, 5 VMs) | 19 |
| Early warning | 10 to 34 s before the VM was ready | Early model, above |
| False VM alarms on unseen normal data | 0 of 1,314 | - |

AI explanations, graded by a second AI (26 of them, out of 5): grounded 4.58, useful 4.23, clear 4.96.

### Live detector (HDFS, 3.5 hours, 2,163,436 lines)

| | Result |
|---|---|
| Flagged pieces that really failed | 96.9% (3,316 of 3,423) |
| New failures flagged | 97.4% (1,635 of 1,679) |
| Incidents raised | 11 |
| Write errors and missing copies | Normal level, so no incident |
| Mass cleanup followed by delete errors | 4 of 4, 23 to 91 s later |

These differ from the log analysis agent because alerting now compares with the usual level.

### Normal alert or anomaly

**Anomaly** = a problem happening far more than usual (wakes the agents). **Normal** = a real problem at its usual level (listed quietly).

| Problem (counted per file piece) | In an anomaly | Failed | Normal | Failed |
|---|---|---|---|---|
| Delete failed, data not found | 1,920 | 100% | 0 | - |
| New data likely to fail | 372 | 98.4% | 1,080 | 94.3% |
| Backup copies missing | 0 | - | 1,073 | 96.4% |
| Errors while saving data | 0 | - | 572 | 100% |
| Empty data received | 41 | 100% | 111 | 100% |
| Extra copies nobody expected | 16 | 100% | 163 | 100% |
| Copying to another server failed | 0 | - | 11 | 100% |
| **Total** | **2,349** | **99.7%** | **3,010** | **96.6%** |

- **Normal does not mean harmless:** most "normal" problems also ended in failure.
- The label says **how unusual the rate is**, not whether a piece will fail.
- We cannot score the normal/anomaly decision itself, because the data has no labels for it.

### Each agent

| Agent | Test | Result |
|---|---|---|
| Log analysis | Precision / recall | 96.9% / 97.4% |
| Correlation | Delete bursts linked to the right cleanup, in order | 4 of 4 |
| Correlation | False links on random healthy pieces | 0 of 20 |
| Correlation | Links judged across all incidents | 6 kept, 20 rejected |
| Prediction | Early model precision / recall | 95.3% / 82.4% |
| Prediction | Cleanup warnings that came true | 4 of 4 |
| Prediction | 5-minute forecasts inside their range | 89% (aimed 90%) |
| Prediction | Forecast error vs guessing "no change" | 7.6 vs 9.2 |
| Recommendation | Expected action given (we wrote both rules and test) | 11 of 11 |
| Recommendation | Said "no action" when all was normal | 7 of 7 |

### Agents working together

| Test | Result |
|---|---|
| Automatic investigations completed | 11 of 11, typically 12 s |
| Answers backed by evidence | 23 of 23 |
| Facts correct | 6 of 6 |
| Trick questions handled | 6 of 6 |
| No looking into the future | 4 of 4 |
| Follow-up questions remembered | 3 of 3 |
| Second AI agreed with the meaning | 25 of 28 |
| Works with AI switched off | 11 of 11 |
| Right agent picked, questions we wrote | 27 of 27 |
| Right agent picked, fresh casual questions | 15 to 17 of 20 |

The chat tests were run before the new 5-minute forecast went in.

## Setup

Needs Python 3.11 or newer and Node 20.

```powershell
python -m venv venv
venv\Scripts\pip install -r requirements.txt
cd frontend; npm install; cd ..
```

Create `.env`:
```
GROQ_API_KEYS=your_key
```

Add the data (not in Git):

| Data | Put it in |
|---|---|
| OpenStack logs and `anomaly_labels.txt` | `data/raw/openstack/` |
| HDFS_v1 from [Zenodo](https://zenodo.org/records/8196385/files/HDFS_v1.zip?download=1) (unzipped) | `data/external/HDFS_v1/` |

Prepare it once, in this order (about 8 minutes):
```powershell
venv\Scripts\python -m backend.data.run_pipeline
venv\Scripts\python -m backend.data.hdfs_pipeline
venv\Scripts\python -m backend.agents.log_analysis.hdfs_prepare
venv\Scripts\python -m backend.live.prepare
venv\Scripts\python -m backend.live.learn
```

## Run

```powershell
venv\Scripts\python -m uvicorn backend.api.main:app --port 8000
```
```powershell
cd frontend; npm run dev
```
Open http://localhost:5173

Alert levels can be changed in `backend/config.py`.

## Tests and experiments (optional)

```powershell
venv\Scripts\python -m backend.agents.team.checks          # quick checks, no AI
venv\Scripts\python -m backend.agents.log_analysis.eval_agent
venv\Scripts\python -m backend.agents.team.evals           # uses much of the AI's free daily limit
```

The Model lab page shows the results of these:

```powershell
venv\Scripts\python -m backend.models.lstm
venv\Scripts\python -m backend.models.transformer          # about 2 hours on a laptop CPU
venv\Scripts\python -m backend.models.context
venv\Scripts\python -m backend.models.cleanup
venv\Scripts\python -m backend.models.changepoint
venv\Scripts\python -m backend.models.forecast             # needs: pip install chronos-forecasting
```

## Folders

| Folder | What is in it |
|---|---|
| `backend/data` | Dataset analysis |
| `backend/agents/log_analysis` | First log analysis agent |
| `backend/live` | Log replay, detector, incidents, forecast |
| `backend/agents/team` | Supervisor, agents, tools, runbooks |
| `backend/models` | Model experiments |
| `backend/api` | API |
| `frontend` | Dashboard |
| `figures` | Diagrams |
| `screenshots` | Pictures used here |

## What to do next

| # | Problem | Fix |
|---|---|---|
| 1 | Supervisor picks the wrong agent for some casual questions (15-17 of 20) | Add examples for prediction vs recommendation, test with questions written by someone else |
| 2 | AI wording can mislead even when numbers are right | Code writes the automatic incident reports |
| 3 | The 5-minute forecast learned from little history, so its ranges are wide | Train it on more days of logs |

## Limits
- Replay of past logs, not a live system.
- One cluster, and failure labels come from rules on the same logs, so real-world scores would likely be lower.
- Burst size cannot be predicted.
- "Accept" records a decision. Nothing is changed on any server.
