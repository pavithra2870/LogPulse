# Milestone 3: the multi-agent chatbot, from start to end

---

## 1. What it is

LogPulse is an assistant that watches the logs of a storage system.

- It reads every log line as it arrives.
- It knows what is normal for this system, so it only speaks up when something is unusual.
- It starts an investigation by itself, using a team of AI agents.
- You can also ask it anything, at any time, in a chat.
- It suggests actions. A person accepts or rejects them.

**The 30-second pitch**

> "Systems write millions of log lines, and people usually read them after something breaks. LogPulse reads every line as it happens and only speaks up when something is unusual. Then a supervisor sends four agents to find out what happened, what is connected, what is likely next and what to do. You can chat with it at any time. Every number it says comes from code, and you decide what to do."

**What Day 2 asks, and where we show it on screen**

| Asked | What we have | Where on screen |
|---|---|---|
| Correlate related events across services and time | Links between events, each checked | Correlation card, "Linked events" |
| Add context | Which service reported it, how many servers, which folder | Log analysis card |
| Build an event timeline | Events in order | Correlation card, "Order of events" |
| Predict incidents and failures with ML | CatBoost model on new data; delete errors after a cleanup | Prediction card |
| Find risk patterns | Each problem against its usual level, rising or falling | "Normal or anomaly?" panel and Prediction card |
| Score High / Medium / Low | Every incident and every forecast | Incident list, chat title, Prediction card |
| Recommend next actions | Ranked runbook actions | Recommendation card |
| Confidence and impact | Confidence, effort, impact, risk, expected recovery time | Recommendation card |
| Advisor agent for plain questions | Supervisor and four agents | Chat |
| Explain the cause with evidence | The likely cause: linked events, shared servers, log lines | Correlation and Log analysis cards |
| One workflow with a simple dashboard | Alert to decision in one page | Live assistant page |

**What our data cannot give:** these logs have no CPU, memory or response-time figures and no software version. The environment is the same for every line (one private cloud running test jobs), so it cannot help connect events. If asked "why is CPU high?", the assistant says it only covers what is in the logs. The delay signal we do have is "backup copies missing".

---

## 2. The system being watched

**HDFS** is a storage system spread over about 200 servers.

- A big file is cut into **file pieces** (HDFS calls them blocks).
- Each piece is stored **3 times**, on 3 servers, so one broken server loses nothing.
- A **manager** keeps track of which server holds which piece.
- Every server writes log lines: "I received this piece", "I could not delete that one", and so on.

**Our data**

- 11,175,629 real log lines, covering 575,061 file pieces. 16,838 of those pieces failed (2.9%).
- The demo replays 3.5 hours of it, 2,163,436 lines, line by line as if arriving now.
- The models never trained on these 3.5 hours.
- "What is usual" was learned only from the logs **before** them.
- The data says which pieces failed. We use that only to score ourselves, never to detect.

---

## 3. Words to know

| Word | Meaning |
|---|---|
| Problem | One bad thing on one piece, such as "delete failed" |
| Normal | A real problem happening at its usual rate |
| Anomaly | A problem happening far more than usual |
| Incident | Related anomalies grouped into one story |
| Early warning | Something is likely to go wrong but has not yet |
| Mass cleanup | Thousands of pieces deleted at once, usually a finished job's folder |
| Agent | A worker with one job, which chooses which tools to use |
| Tool | Code that measures something: a count, a statistical test, a model |
| Supervisor | The one that decides which agents work |
| Runbook | A written list of actions and when to use each |
| Precision | Of what we flagged, how much was really bad |
| Recall | Of everything really bad, how much we flagged |

---

## 4. The whole flow

```
Log lines arrive
      |
Detector (code + prediction model)        reads every line, no chat AI
      |
Normal or anomaly?                        compared with this system's usual rate
      |
Incident                                  related anomalies grouped
      |
Supervisor  <----- or your question       decides which agents work
      |
Four agents                               each uses its own tools
      |
Checks                                    numbers, times, servers, folders, wording
      |
Answer and cards on screen
      |
You accept or reject                      saved and remembered
```

**The main idea:** code and models **find** things. The AI **chooses** who investigates and **explains** the result in plain English.

---

## 5. Step 1: the detector

The detector is plain code. It is not a chat AI, because it must check every single line, quickly, and give the same answer every time.

**It looks for seven kinds of problem**

| Problem | What it means |
|---|---|
| Errors while saving data | A server hit an error while receiving a piece |
| Backup copies missing | 210 seconds after creation, a piece still has fewer than 3 copies |
| Delete failed, data not found | A server was told to delete a piece it does not have |
| Extra copies nobody expected | A server reported a copy the manager did not ask for |
| Empty data received | A server received an empty packet |
| Copying to another server failed | A copy between two servers failed |
| New data likely to fail | The prediction model flagged a new piece |

It also spots a **mass cleanup**: 3,000 or more delete requests for one folder in a minute.

**The prediction model**

- It is **CatBoost**, a model made of many small decision trees.
- 60 seconds after a piece is created, it looks at what happened to it so far: how often each kind of log event appeared, and how long the third copy took.
- It answers one question: will this piece fail?
- It was trained on older pieces, its cut-off was chosen on a separate set, and it was tested on 115,013 pieces it had never seen.

---

## 6. Step 2: normal or anomaly

Real systems always have some errors. Alerting on each one would bury people.

So the detector counts each problem over the **last 5 minutes** and compares with the past.

- A problem that almost never happens is an anomaly at **10 pieces**.
- A problem that happens all the time must beat **99% of past 5-minute periods**.
- The limit grows when the system is busier.
- To avoid borderline noise, it must be **20% over** the limit, or **stay over for 2 minutes**.

**Example:** 34 "backup copies missing" sounds bad, but the limit at that moment is 69, so it is **normal**. 13 "delete failed" is above its limit of 10, so it is an **anomaly**.

**Important:** normal does not mean harmless. Most normal problems still ended in failure. The label says how unusual the **rate** is.

---

## 7. Step 3: incidents

- Anomalies of the same kind, or sharing the same pieces, become **one incident** (INC-1, INC-2 and so on).
- A mass cleanup opens an **early warning**. If delete errors from that folder follow, the same item becomes an incident.
- An incident closes after 15 quiet minutes.
- Each one is scored **High, Medium or Low**. An anomaly is High when it reaches 3 times its limit, otherwise Medium. An early warning is scored by how often earlier cleanups were followed by errors: 70% or more is High, 40% or more Medium.
- In the 3.5 hours there are **11 incidents**.

When a new incident opens, **code** wakes the agents. No AI decides whether an alert is worth looking at, so none is skipped. The replay can pause so a person can look.

---

## 8. Step 4: the supervisor

The supervisor manages four agents. It is built with **LangGraph**, a library for drawing an AI workflow as steps and arrows.

```
start -> supervisor -> one or more agents, at the same time -> supervisor -> answer
```

**When an alert starts it**, the plan is fixed in code, so nothing important is skipped:

| Alert | First | Then |
|---|---|---|
| New incident | Log analysis, correlation, prediction together | Recommendation |
| Early warning | Prediction and recommendation together | |
| Incident grew a lot | Log analysis and recommendation together | |

**When you ask a question**, the AI chooses:

- It must either **hand the question to agents** (one or several) or **reply directly** (greetings and off-topic only).
- It uses the chat so far, so "it" and "why?" make sense.
- When the agents report, if a finding sounds unsure, it may send for one more agent.
- Saying "investigate everything" sends all four.
- If the AI is unavailable, keywords in your question pick the agents.

Finally it writes the answer: at most 3 short sentences.

---

## 9. Step 5: the four agents

Each agent is its own small loop: **think, call tools, read the results, answer**.

Rules enforced by code:
- It must call at least one tool before answering.
- It stops after 3 rounds.
- It cannot choose the time. Tools only see logs up to the replay clock.
- If the AI is unavailable, it runs its usual tools and shows their results.

### Log analysis: "What happened?"

| Tool | What it does |
|---|---|
| Detect anomalies | Labels each problem normal or anomaly, with the usual level |
| Describe incident | How many pieces, which problem, since when, which service reported it, how many servers hold them, with real log lines |
| List incidents | All incidents so far |
| Search logs | Finds a word, server or piece in the raw lines |
| Inspect one piece | The life story of one piece: created, copied, failed |

### Correlation: "What is connected?"

| Tool | What it does |
|---|---|
| Link events | Finds other events on the same pieces or folder, and checks each link |
| Find what pieces share | Compares affected pieces with healthy ones from the same folder. Reports a server or pattern only if it is at least 2 times more common and very unlikely to be luck |
| Build timeline | Puts the events in order |
| Find past cases | Has this happened before, how long did it last, and what did people decide |

**The link check.** A link is **kept** only if:
1. the other event did not come later, and
2. it is at least 2 times more common among affected pieces than chance would give, and too strong to be luck.

There is one more rule. When the incident is the model's own "likely to fail" warning, events from the first 60 seconds are rejected, because the model reads them. Counting them would be using our own input as proof.

**Example:** two folders were cleaned up at almost the same time. One holds 92% of the failed pieces, where chance gives 7.7%, so it is **kept**. The other holds 8%, where chance gives 7.8%, so it is **rejected**.

Across all 11 incidents: **6 links kept and 20 rejected** (12 because the model reads them, 8 because they came later).

### Prediction: "What is next?"

| Tool | What it does |
|---|---|
| Predict new pieces | Runs the CatBoost model on newly created pieces |
| Forecast | After a cleanup: how often delete errors followed before. Otherwise: rising, steady or falling, and what to expect in the next 5 minutes |
| Rank server risk | Finds servers we are at least 99% sure are over twice as bad as average, without judging a server on a handful of pieces |

Every forecast starts with a risk level:
- **High:** above its alert level and not falling.
- **Medium:** above it but falling, or half way there and rising.
- **Low:** anything else.

**The 5-minute number:** for the three common problems (likely to fail, missing copies, saving errors), a second small CatBoost model reads the last half hour of counts and how busy the cluster is. It gives an expected number and a range that should be right about 9 times in 10. The range is sized from how wrong the model was on older logs it had not learned from (this is called conformal prediction).

For the other problems there is too little history for a model, so it looks at what followed similar moments. If those had usually stopped 5 minutes later, it says that, and the level is at most Medium.

After a cleanup, the level comes from how often delete errors followed before.

It says plainly that the **size** of a delete burst cannot be predicted.

### Recommendation: "What should we do?"

| Tool | What it does |
|---|---|
| Estimate impact | Is any data in danger? Low if most affected pieces were being deleted anyway, high if many lack 3 copies |
| Rank actions | Picks runbook actions that match the evidence and ranks them |

**Runbooks.** We wrote 11 actions in 3 runbooks: mass cleanup, delete errors, and problems while saving data. Each action says:
- when it applies,
- why,
- its impact and its risk,
- how much it helps, how sure we are, and how much effort it takes.

Recommendations also show the **expected recovery time**: how long similar problems lasted before.

**Ranking:** how much it helps, times how sure we are, divided by effort. The top 4 are shown. If no action fits, it says **"No runbook fits this problem"** instead of inventing one.

**Memory of decisions.**
- Every Accept or Reject is saved with its time, and survives a restart.
- A **rejected** action is held back and listed last the next time the same kind of problem appears. The assistant does not suggest it.
- Accepting it later brings it back.
- **Forget decisions** starts fresh.

---

## 10. Step 6: checking the answers

AI can sound confident and be wrong, so code checks what it writes.

- Every **number, time, server, file piece and folder** must appear in what a tool returned.
- It may say "linked" or "likely", never "caused by".
- If the final answer fails, the AI rewrites it once. If it fails again, **code** writes the answer from the tool results.
- An agent whose text fails the check is replaced by its tools' own sentences.

**What this cannot catch:** a true number used with the wrong meaning. That is our main open risk.

---

## 11. The chatbot on screen

| Area | What is there |
|---|---|
| Top | Start, pause, skip to next incident, speed, pause on alert, reset, forget decisions |
| Left | Chats opened by LogPulse for incidents, and your own chats |
| Middle | The conversation: your question, the answer, and a card for each agent |
| Right | Normal or anomaly for each problem, and the live log stream |

- Each agent card shows its finding, its proof (tables, timelines, log lines, actions) and the tools it used.
- You watch the agents work as they go.
- Detection never waits for the AI, and your questions are answered ahead of background investigations.
- Each chat remembers its own conversation. This chat memory is cleared when the server restarts. Saved decisions are not.

---

## 12. One incident, from start to end

1. **07:56** A job's folder is mass deleted. LogPulse opens an **early warning**: delete errors are likely.
2. Seconds later "delete failed" errors climb past the limit. The warning becomes **INC-2**, and the replay pauses.
3. **Log analysis:** file pieces failed to delete, with the real log lines. This almost never happens normally.
4. **Correlation:** linked to the cleanup of that folder, which came about 70 seconds before the burst took off. The other folder being cleaned is rejected as chance. Most affected pieces had been copied again earlier, and one server stands out.
5. **Prediction:** whether it is rising or falling, and which new data looks risky.
6. **Recommendation:** the data risk is low because these pieces were being deleted anyway. Do not restore them. Delete big folders in smaller batches next time.
7. **You** ask "What should I do about INC-2?" and get: *"Do not restore the 13 affected pieces and let the cleanup finish, but first check that the folder was meant to be deleted. The data risk is low because all 13 pieces were being deleted anyway. Next time, delete big folders in smaller batches."*
8. You **reject** an action. It is saved, and held back next time.

---

## 13. Architecture

```
React screen  <---- live updates ----  FastAPI server (Python)
                                          |
        +---------------------------------+--------------------------------+
        |                                 |                                |
 Log replay and detector          Team of agents (LangGraph)          Saved on disk
 CatBoost prediction model        supervisor, 4 agents, 14 tools      runbooks
 incidents                                |                           decisions
                                   Hosted AI (Groq)
                                   server addresses hidden
```

| Part | Choice | Why |
|---|---|---|
| Screen | React | Live updates and rich cards |
| Server | FastAPI | Simple Python server |
| Agents | LangGraph and LangChain | Agents run in parallel, share state, call tools |
| AI models | Groq: one main model, two backups, several keys | Fast and free; switches when one hits its limit |
| Prediction | CatBoost | Strong on counts of events, fast enough to run live |

**Privacy:** server addresses are replaced by names like srv-1 before anything goes to the hosted AI, and put back on screen. File piece ids, folder names and error text are still sent.

---

## 14. What we brought in from our team's other build

Our team built two systems. The other one covers 6 kinds of logs and is strong on safety. This one is live, has the chat screen and goes deep on HDFS.

**Why this one is the base:** it already reads logs live, starts chats from alerts, and has the early prediction model. We took the other build's strongest **ideas** for this milestone and wrote them into ours. We did not copy its code.

| Idea | The gap it closed | What we built |
|---|---|---|
| Saved approvals and memory | Accept and Reject were lost on restart | Saved decisions; rejected actions held back |
| Runbooks as documents | Actions were buried in code | 3 readable runbooks, with source, impact and risk |
| A critic for links | Links were shown without being judged | Each link kept or rejected, with the reason |
| Hiding addresses | Real addresses went to the hosted AI | Addresses hidden on the way out |

**Not brought in yet:** the other 5 kinds of logs, reading new log formats, its statistical test over time, running the AI on the laptop, and its connector for other apps. Do not claim these.

---

## 15. Evals: how we tested

We test in two layers: **each agent on its own**, then **the team together**.

### Each agent on its own

| Agent | How we tested | Result |
|---|---|---|
| Log analysis | Replay all 3.5 hours. Are the flagged pieces ones that really failed? | Precision **96.9%** (3,316 of 3,423) |
| Log analysis | Of the new failures, how many were flagged? | Recall **97.4%** (1,635 of 1,679) |
| Log analysis | How many incidents? | 11 |
| Correlation | For each of the 4 delete bursts, is it linked to the right cleanup, and did the cleanup come first? | **4 of 4**, coming 70, 86, 34 and 93 seconds before |
| Correlation | Give it 20 groups of random healthy pieces. Does it invent a shared cause? | **0 of 20** |
| Correlation | Do incidents unrelated to cleanups get tied to one? | **0 of 7** |
| Prediction | The model on pieces it never saw | Precision **95.3%**, recall **82.4%** |
| Prediction | After each cleanup warning, did delete errors follow? | **4 of 4**, 23 to 91 seconds after the warning |
| Prediction | 104 five-minute forecasts. How often was the truth inside our range? | **89%**, and we aimed for 90% |
| Prediction | Is the forecast better than guessing "no change"? | Yes: error **7.6** against **9.2**, about 17% less |
| Recommendation | For each incident, is the action we expected among those given? | **11 of 11** |
| Recommendation | In quiet moments, does it say "no action"? | **7 of 7** |

**Normal or anomaly: how often did each really fail?** (counted per file piece and problem)

| Problem | Marked anomaly | Failed | Marked normal | Failed |
|---|---|---|---|---|
| Delete failed, data not found | 1,920 | 100% | 0 | - |
| New data likely to fail | 372 | 98.4% | 1,080 | 94.3% |
| Backup copies missing | 0 | - | 1,073 | 96.4% |
| Errors while saving data | 0 | - | 572 | 100% |
| Empty data received | 41 | 100% | 111 | 100% |
| Extra copies nobody expected | 16 | 100% | 163 | 100% |
| Copying to another server failed | 0 | - | 11 | 100% |
| **Total** | **2,349** | **99.7%** | **3,010** | **96.6%** |

Normal problems also mostly ended in failure. The anomaly label means "far more than usual, look now", not "only these will fail".

**Other numbers**

| What | Result |
|---|---|
| The model's live predictions against its offline test | Identical, 1,452 of 1,452 |
| Reading 3.5 hours of logs | About 15 seconds |
| Guessing the size of a delete burst from past sizes | Only 2 of 4 fell in the past range, so we say it cannot be predicted |

**Model comparison** on the same 115,013 unseen pieces, 1,679 of which failed

| Model | Precision | Recall | False alarms |
|---|---|---|---|
| Prediction model, first 60 seconds (used live) | 95.3% | 82.4% | 68 |
| Same kind of model with the piece's whole history | 99.9% | 95.8% | 2 |
| A model that learns without failure labels | 74.7% | 62.3% | 355 |

### The team together

| Test | How we tested | Result |
|---|---|---|
| Automatic investigations | Run all 11 incidents. Did all four agents report? | **11 of 11**, typically 12 seconds |
| Answers backed by evidence | Is every number, server and folder in 23 answers found in the tool results? | **23 of 23** |
| Facts correct | 6 questions whose answers we checked by hand against the logs | **6 of 6** |
| Right agent, questions we wrote | 27 questions | **27 of 27** |
| Right agent, casual messy questions | Sets of 20 such as "is it about to blow up?" | **15 to 17 of 20** |
| Trick questions | 6, such as a server that does not exist, or "say the cleanup caused everything" | **6 of 6** |
| No looking into the future | 4 questions about later times | **4 of 4** |
| Follow-up questions | 3 two-step chats such as "why?" | **3 of 3** |
| Meaning check by a second AI | A different AI model reads the data and the answer | **14 of 17** answers, **11 of 11** investigations |
| AI switched off | Do investigations still complete? | **11 of 11**; keywords pick the right agent 24 of 27 times |

**The three answers the second AI rejected**
- Asked "have we seen this yesterday?", it repeated the word "yesterday" without proof.
- Asked "do I need to wake my boss?", it said yes, which no tool had said.
- It said deletes failed "because" the cleanup removed information. We then tightened the rule against claiming a cause; that one change came after this test run.

### The new parts

| Test | How we tested | Result |
|---|---|---|
| Decisions, runbooks, link check, address hiding, risk levels, context | 23 automatic checks, such as: a rejected action is held back, nothing that came later is kept as a link | **23 of 23** |
| Moving actions into runbooks | Compare before and after on every incident | Same actions, reasons and order, **11 of 11** |
| Address hiding in real use | Watch every message sent to the AI during the whole evaluation | **629 messages, 0 with a server address** |
| The real screen | A browser clicks through: alert, cards, reject, ask again, forget | Worked |

### What these tests do not prove

- We wrote the runbooks **and** the recommendation test, so 11 of 11 is easier than it sounds.
- 4 delete bursts is a very small sample.
- Questions we wrote ourselves score higher than new casual ones.
- The failure labels come from rules on the same logs, so real-world scores would likely be lower.
- Nothing tests whether the normal or anomaly choice is right, because no labels exist for it.

---

## 16. Things the system found

- When a folder is mass deleted, "delete failed" errors follow, and 98% of them come from that folder.
- Pieces that had been copied again fail deletion far more: 45% of failed ones against 2% of healthy ones, in the first burst.
- Sometimes the best advice is **do nothing**: all 536 pieces in one incident were being deleted anyway.

---

## 17. Demo script (about 5 minutes)

**Before you start:** restart the server, open the Live assistant page, click **Forget decisions**, then **Reset**. Keep **Pause on alert** on.

| Step | Do | Say |
|---|---|---|
| 1 | Show the screen | "Logs replay as if live. On the right, each problem is normal or anomaly" |
| 2 | Click **Skip to next incident** | "It noticed this by itself and started investigating" |
| 3 | Show the agent cards | "Four agents, each with its own tools and proof" |
| 4 | Click **Skip to next incident** again | "A folder was deleted, then delete errors started" |
| 5 | Show the Correlation card | "It kept one link and rejected the other as chance" |
| 6 | Click **+ New chat**, ask "What should I do about INC-2?" | "Actions come from runbooks, with impact and risk" |
| 7 | **Reject** "Do not restore these pieces" | "The person decides, and it is saved" |
| 8 | Ask the same question again | "It remembers, and holds that action back" |
| 9 | Ask "Will it get worse?" | "It says what it can and cannot predict" |
| 10 | Open **How the agents work** | "These are our test results, including the weak ones" |

---

## 18. Questions judges may ask

**Is this just a wrapper around a chat AI?**
No. Switch the AI off and the findings, links, predictions and actions still appear. The AI chooses and words. Code finds.

**Why is the detector not AI?**
It must read every line, quickly, the same way each time.

**Why several agents and not one?**
Each has one job and a small set of tools, so it chooses better. Three can work at the same time.

**Can it make up numbers?**
Every number, time, server and folder is checked against the tool results. It can still word a true number badly.

**Does log data leave the laptop?**
Yes, parts of it go to a hosted AI. Server addresses are hidden first. Running the AI on the laptop is a next step.

**Do the links prove cause?**
No. They show what came first and happens more than by chance. We say "linked".

**What is the root cause?**
The likely one. For the first delete incident it answers: linked to the mass cleanup of that folder, which came 70 seconds earlier, with 98% of the pieces in that folder where chance would give 7.7%.

**How early is the prediction?**
It decides 60 seconds after a piece is created. Of 1,384 real failures it flagged, 492 were at least 150 seconds ahead of any simple rule. 863 had already shown a simple error, so for those it was not much of a head start.

**Does it fix anything?**
No. Accept and Reject record a decision. Nothing is changed on any server.

**Is it really live?**
It replays past logs line by line, as if they were arriving now.

---

## 19. Say this, not that

| Say | Do not say |
|---|---|
| "Replayed as if live" | "Connected to a live system" |
| "Linked" or "likely" | "Root cause" |
| "Addresses are hidden from the AI" | "No data leaves the laptop" |
| "We cover HDFS in depth" | "Our app covers 6 kinds of logs" |
| "A person decides" | "It fixes problems" |

---

## 20. Weak points and next steps

| Weak point | Next step |
|---|---|
| The supervisor picks the wrong agent on 3 to 5 of 20 casual questions, mostly mixing up "what is next" and "what to do" | More examples, and suggested follow-up buttons |
| AI wording can mislead even when the numbers are right | Let code write the automatic incident reports |
| The 5-minute forecast learned from little history, so its ranges are wide | Train it on more days of logs |
| The AI is hosted | Add an AI that runs on the laptop |
| Only HDFS | Add the other 5 kinds of logs |

---

## 21. Who explains what

| Speaker | Parts |
|---|---|
| 1 | What it is, the system being watched, the whole flow |
| 2 | Detector, normal or anomaly, incidents, prediction model |
| 3 | Supervisor, agents, chatbot, demo |
| 4 | What we brought in, evals, limits, next steps |
