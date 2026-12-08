# LogPulse

AI agents that read logs, spot unusual behaviour, warn early and suggest what to do.

## About

**The problem:** systems write millions of log lines, and engineers usually read them only after something breaks.

**What LogPulse does:** it watches the logs, tells apart everyday errors from real anomalies, warns before failures where it can, and explains each one with proof from the logs.

- **Detects** unusual behaviour by comparing with the system's own history
- **Predicts** which new data will likely fail, from its first 60 seconds
- **Connects** related events, such as a mass cleanup followed by delete errors
- **Recommends** actions from a runbook, ranked
- **Chats** with you about any of it, and starts the conversation itself when something is wrong

Code and models find the problems. The AI decides who investigates and puts it into plain English.

**Data:** public logs from [loghub](https://github.com/logpai/loghub): OpenStack (a cloud that runs virtual machines) and HDFS (a storage system that keeps 3 copies of every file piece).

**Built with:** Python, LangGraph, LangChain, Groq, CatBoost, FastAPI, React.

Built for a Bosch hackathon: *LogPulse, Predictive Incident Intelligence*.

### Multi-agent assistant
- HDFS logs are replayed as if live.
- The detector (rules + early CatBoost model) labels problems **normal** or **anomaly**.
- An anomaly opens an incident and wakes the **supervisor** by itself. You can also ask anytime.

| Agent | Answers |
|---|---|
| Log analysis | What happened? |
| Correlation | What is connected? |
| Prediction | What is next? |
| Recommendation | What should we do? |

## Highlights

**What the agents found by themselves**
- When a job's folder is mass deleted, "delete failed" errors follow. 98% of them come from that folder (4 of 4 times in the replay).
- Pieces that had been copied again fail deletion far more: 45% of failed ones, against 2% of healthy ones (first burst).
- Sometimes the right advice is **do nothing**: all 536 pieces in one incident were being deleted anyway, so no wanted data was at risk.

**What makes the agents trustworthy**
- **Not an AI wrapper:** with the AI switched off, all findings and actions still appear.
- **Checked answers:** every number, time, server and folder must come from a tool.
- **No peeking:** agents see logs only up to the replay clock.
- **Honest:** they say "likely", not "caused", and say when something can't be predicted.
- **Predicts live:** the early model's live predictions match the offline test exactly (1,452 of 1,452).
- **Fast:** the detector can read 3.5 hours of logs in about 15 seconds; a full investigation takes about 7 seconds.

## Results

**Precision:** of what we flagged, how much really failed. **Recall:** of all real failures, how many we flagged.

### What we found in the data

| OpenStack (207,820 lines) | HDFS (11,175,629 lines) |
|---|---|
| Failure run has 0 error lines | 98% of warnings are one harmless message |
| Failed VMs are slow: 22 to 44 s to start, normal is 13.1 s | 16,838 of 575,061 file pieces failed (2.9%) |
| Only 4 of 198 "abnormal" VMs really failed | 4 of 203 servers: 10-22% of writes linked to failures, average 2.7% |
| Cloud went quiet for 5.6 hours after a login failure | Biggest spike (644,359 lines in 10 min) was harmless cleanup |

### Models (HDFS, on 115,013 unseen pieces, 1,679 failed)

| Model | Precision | Recall | F1 | False alarms |
|---|---|---|---|---|
| **Early CatBoost (first 60 s)** | 95.3% | 82.4% | 0.884 | 68 |
| Full CatBoost (whole history) | 99.9% | 95.8% | 0.978 | 2 |
| Isolation Forest (no labels) | 74.7% | 62.3% | 0.679 | 355 |

Calling everything healthy scores 98.5% accuracy, so we don't quote accuracy.

### Log analysis agent (Milestone 2)

| | OpenStack | HDFS |
|---|---|---|
| Precision / recall / F1 | 80% / 100% / 0.89 | 93.8% / 97.2% / 0.955 |
| Alerts | 1 incident (4 of 4 failures, 5 VMs) | 19 |
| Early warning | 10 to 34 s before the VM was ready | Early model, above |
| False VM alarms on unseen normal data | 0 of 1,314 | - |

AI explanations, graded by a second AI (26 of them, out of 5): grounded 4.58, useful 4.23, clear 4.96.

### Live detector (Milestone 3, HDFS, 3.5 hours, 2,163,436 lines)

| | Result |
|---|---|
| Flagged pieces that really failed | 96.9% (3,316 of 3,423) |
| New failures flagged | 97.4% (1,635 of 1,679) |
| Incidents raised | 11 |
| Write errors and missing copies | Normal level, so no incident |
| Mass cleanup followed by delete errors | 4 of 4, 23 to 91 s later |

These differ from Milestone 2 because alerting now compares with the usual level.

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
| Prediction | Early model precision / recall | 95.3% / 82.4% |
| Prediction | Cleanup warnings that came true | 4 of 4 |
| Prediction | 5-minute forecasts inside their range | 60% (aimed 60%) |
| Prediction | Forecast error vs guessing "no change" | 8.9 vs 9.2 |
| Recommendation | Expected action given (we wrote both rules and test) | 11 of 11 |
| Recommendation | Said "no action" when all was normal | 7 of 7 |

### Agents working together

| Test | Result |
|---|---|
| Automatic investigations completed | 11 of 11, typically 7 s |
| Answers backed by evidence | 23 of 23 |
| Facts correct | 6 of 6 |
| Trick questions handled | 6 of 6 |
| No looking into the future | 4 of 4 |
| Follow-up questions remembered | 3 of 3 |
| Second AI agreed with the meaning | 27 of 28 |
| Works with AI switched off | 11 of 11 |
| Right agent picked, questions we wrote | 27 of 27 |
| Right agent picked, fresh casual questions | 16 of 20 and 17 of 20 |

The supervisor's hand-off was changed after most of these tests. Only agent choice and the browser demo were rechecked.

## Setup

Needs Python 3.12 and Node 20.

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

## Evals (optional)

```powershell
venv\Scripts\python -m backend.agents.log_analysis.eval_agent
venv\Scripts\python -m backend.agents.team.evals
```
The second one uses much of the AI's free daily limit. Don't run it just before a demo.

## Folders

| Folder | What is in it |
|---|---|
| `backend/data` | Milestone 1 analysis |
| `backend/agents/log_analysis` | Milestone 2 agent |
| `backend/live` | Log replay, detector, incidents |
| `backend/agents/team` | Supervisor, agents, tools, runbook |
| `backend/api` | API |
| `frontend` | Dashboard |
| `figures` | Diagrams |

## What to do next

| # | Problem | Fix |
|---|---|---|
| 1 | Supervisor picks the wrong agent for some casual questions (16-17 of 20) | Add examples for prediction vs recommendation, add "Also ask" buttons, test with questions written by a teammate |
| 2 | AI wording can mislead even when numbers are right | Code writes the automatic incident reports |
| 3 | The 5-minute forecast barely beats guessing "no change" | Show only rising / steady / falling, and lead with the early model and cleanup warning |

## Limits
- Replay of past logs, not a live system.
- HDFS failure labels come from rules on the same logs, so real-world scores would likely be lower.
- Burst size cannot be predicted.
- "Accept" records a decision. Nothing is changed on any server.
