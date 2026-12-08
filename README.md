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
