# LogPulse: Milestone 2 speaking guide

**Milestone 2 asks for:** build the Log Analysis Agent, detect unusual patterns and error spikes, and identify early warning signals with evidence.

## The 30-second answer

> "We built a Log Analysis Agent with LangGraph. It reads logs in time order, raises an alert as a problem shows up, explains it in plain English and proves it with real log lines. Code and models decide what is wrong; the AI only explains it. In our cloud data it caught all 4 failures, warning 10 to 34 seconds early. In our storage data it covered 97% of failed pieces, and it can predict 82% of failures within the first 60 seconds."

## Numbers to remember

| | OpenStack (cloud) | HDFS (storage) |
|---|---|---|
| What we replay | One run of 18,434 lines, 198 virtual machines (VMs) | 2,163,436 lines, 115,013 blocks (3.5 hours) |
| Real failures | 4 VMs | 1,679 blocks |
| Alerts | 1 incident covering 5 VMs | 19 alerts of 6 kinds |
| Recall (failures found) | **100%** (4 of 4) | **97.2%** (1,632 of 1,679) |
| Precision (alarms right) | **80%** (4 of 5) | **93.8%** |
| F1 | 0.89 | 0.955 |
| Early warning | 10 to 34 s before the VM was ready | Early model at 60 s: 95.3% precision, 82.4% recall |

---

## 1. Quick revision of Milestone 1

You may be asked how this connects.

- We analysed **11.4 million log lines** from two systems.
- **Loud does not mean broken.** The cloud failure run had **zero errors**. In storage, **98% of warnings** were a false alarm.
- Cloud failures are **slow**: one VM step took 22 to 44 seconds instead of 13.
- Storage failures often go **missing**: copies never arrive.
- **Accuracy misleads** when failures are rare.

**The link:** Milestone 1 found the signals. Milestone 2 turns them into an agent that watches for them.

---

## 2. How the agent works

**The one rule: code finds the problems, AI explains them.**

| Step | What happens | OpenStack | HDFS |
|---|---|---|---|
| 1 Load | Read the logs | One run | The last 20% of the log |
| 2 Check | Two checks run side by side | VM checks and system checks | Live rules and the early model |
| 3 Decide | Keep what matters | Set aside one-off spikes, group similar VMs | Group problems into bursts, full model confirms |
| 4 Explain | AI writes what, possible cause, next step | Same | Same |
| 5 Verify | Check the AI against the logs | Same | Same |

**Why LangGraph?** Each step is a separate box that passes its result to the next. Two checks can run side by side, and the next agents plug into the same structure.

**Why not give all the logs to the AI?** It would be slow and expensive, and it can invent things.

**Which AI?** A Groq-hosted open model writes the text (gpt-oss-120b). If it fails or invents a number, a rule-written explanation is used instead, so an alert always has text.

### What every alert contains
Time, what happened, how serious, confidence, the proof (real log lines), possible cause, next step, and which check found it. **This is what the next agents will read.**

---

## 3. OpenStack: the cloud agent

### VM checks
1. **Live start-time alarm.** A healthy VM starts about **13.1 s** after its disk image is created. The slowest healthy one took **15.3 s**. If a VM has not started after **16.3 s**, raise the alarm **right then**, without waiting to see how it ends.
2. **Slow-start rule.** Compares the total start time with normal (19.7 s).
3. **Isolation Forest.** A model that learns what healthy VMs look like and flags odd ones.

The alarm also works for a VM that **never** finishes starting. Our data has no such case, so that part is untested.

### System checks
Login service failure, traffic going quiet, slow API requests, and a cleanup job that keeps crashing.

### What it found

**Failure run: one incident, "VMs slow to start"**

| VM | Start time | Warned early by | Really failed? |
|---|---|---|---|
| 544fd51c | 34.6 s | 25.5 s | yes |
| ae651dff | 22.4 s | 13.2 s | yes |
| a445709b | 44.5 s | 34.4 s | yes |
| d7d68893 | 19.8 s | 10.4 s | not labelled |
| 1643649d | 25.2 s | 15.0 s | yes |

The fifth VM is slower than every healthy VM, so it may be a real failure nobody labelled.

**Normal runs** (nothing was injected, yet real problems exist):
- The login service failed at 06:25 on both days.
- The cloud then went quiet: requests fell from 67.6 to 0.2 a minute.
- Slow API requests, and a cleanup job crashing repeatedly.
- **No VM alarms.**

**Why is there only one alert in the failure run?** Because there is only one kind of failure in it. Five near-identical alerts would be noise.

---

## 4. HDFS: the storage agent

**Reminder:** HDFS cuts files into **blocks** (we call them "file pieces" on screen) and keeps **3 copies** of each.

### Two layers
1. **Early model: the warning.** Looks at a block's **first 60 seconds** and says whether it will probably fail.
2. **Live rules: the problem as it happens.** For example, no 3 copies after **210 seconds**.

A third, **full model**, reads the whole history afterwards to **confirm** each alert.

### How the models were tested fairly
- Blocks in time order: **first 60% to train, next 20% to set the alarm level, last 20% to test**.
- Columns that would give away the answer were removed.
- The agent replays only the test part, which the models never saw.

| Model | Precision | Recall | F1 | Caught | False alarms |
|---|---|---|---|---|---|
| **Early: first 60 s** | **95.3%** | **82.4%** | 0.884 | 1,384 | 68 |
| Full: whole history | 99.9% | 95.8% | 0.978 | 1,609 | 2 |
| Isolation Forest (no labels) | 74.7% | 62.3% | 0.679 | 1,046 | 355 |

Out of 115,013 blocks, 1,679 failed. **Calling everything healthy scores 98.5% accuracy**, so never quote accuracy alone.

**Why 60 seconds?** In an early quick test, waiting 30 seconds caught fewer failures, and waiting 120 seconds added little but raised more false alarms.

**What the early model adds:** it flagged **492 failed blocks at least 150 seconds before any rule** noticed them, and 29 that no rule ever noticed. The other 863 had already tripped a rule by the 60-second mark.

### The 19 alerts

| Alert on screen | What it means | Blocks | Really failed |
|---|---|---|---|
| New data likely to fail | Early model warning | 1,452 | 1,384 (95.3%) |
| Backup copies missing | No 3 copies after 210 s | 1,073 | 1,034 (96.4%) |
| Errors while saving data | An error during writing | 571 | 571 (100%) |
| Delete failed, data not found | Server did not have the block | 247 | 247 (100%) |
| Extra copies nobody expected | Duplicate or leftover copy | 177 | 177 (100%) |
| Empty data received | Nothing arrived while saving | 152 | 152 (100%) |

One block can appear in more than one alert type.

**Why group them?** With 1,679 failed blocks, one alert each would bury the engineer. An alert is raised when **10 blocks** show the same problem, and it grows from there.

---

## 5. Evaluation framework

We wrote our own, with four questions.

| Question | How we measured | Result |
|---|---|---|
| **1. Does it find failures?** | Precision, recall, F1 against labels | OpenStack 80% / 100%. HDFS 93.8% / 97.2% |
| **2. Does it warn early?** | Seconds of warning; early vs full model | 10 to 34 s; 82% of failures by 60 s |
| **3. Can we trust the text?** | Number check, real log lines, AI judge | 26 of 26 pass both checks |
| **4. Is it reliable and fast?** | Run twice, time it, test on unseen normal data | Same alerts, 3 to 6 s, 0 false VM alarms |

### The AI judge
A second model from a **different family** than the writer graded all 26 explanations.

| Out of 5 | Average | Scored 4 or 5 |
|---|---|---|
| Grounded in the logs | **4.58** | 25 of 26 |
| Useful next step | **4.23** | 23 of 26 |
| Clear English | **4.96** | 26 of 26 |

**What it caught:** one explanation mentioned errors that were not in its log lines, and two next steps were weak. The number check cannot catch that kind of mistake, which is why we use both.

**Why not an off-the-shelf eval tool?** Most of the agent is rules and models, which need precision and recall. Only the text needs a judge.

---

## 6. What we learned

1. **Raise the alarm before the ending.** Waiting for a VM to finish tells you what happened. Timing how long it has been waiting lets you act.
2. **Warn, then confirm.** A quick, rougher signal first, and a more certain one later.
3. **Group alerts.** Fewer, bigger alerts are easier to act on.
4. **A simple rule can match a model.** In OpenStack the slow-start rule alone scores the same as rule plus Isolation Forest.
5. **A model is only as good as what it is shown.** The Isolation Forest caught **0 of 4** without timing information.
6. **Check what the AI writes.** It sometimes sounds right and is not.
7. **Test on data the model never saw.**

## 7. Mistakes we made, and the fixes

| Mistake | Fix |
|---|---|
| First version only judged VMs after they finished, so a stuck VM was skipped | Added the live alarm. Warnings also got earlier: from 3-27 s to 10-34 s |
| The AI returned empty answers with its "thinking" mode on | Turned that down, then moved to a faster provider |
| The AI did its own subtraction and made new numbers | The number check rejects them, and we told it not to calculate |
| For the same slow step, the AI blamed different parts for different VMs | Grouped them into one incident with one explanation |
| The AI suggested a wrong command | Told it to write next steps in plain words |
| An early alert quoted a total it could not have known yet | Alerts now say only what was known when they were raised |
| First HDFS version raised 41 alerts | Longer grouping, now 19 |
| Alert wording was too technical | Rewrote titles in everyday language |

---

## 8. Limits to admit if asked

- **It replays past logs.** It is not connected to a live system (live integration is out of scope).
- **The agent analyses a run first, then plays it back.** Each alert is timed using only the logs up to that moment.
- **Only 4 real failures in OpenStack.** Too few to promise the same elsewhere.
- **HDFS labels were made by rules on these same logs,** so a live system would likely score lower.
- **We tuned grouping and wording after seeing results,** so the agent was not tested fully blind.
- **The "possible cause" is a suggestion,** not a proven root cause. Linking causes is the next agent's job.
- **No live CPU or memory data** in either dataset.
- **An AI grading an AI** is a guide, not proof.

---

## 9. Demo order (about 5 minutes)

1. **Results page, pipeline picture (45 s).** "Code finds, AI explains, then we verify."
2. **Agent, OpenStack, Failure run (90 s).** Run it. Pause, then Next alert. "The agent is warning now, before this VM has finished." Then Show all and point at the five VMs and the log proof.
3. **Normal run 2 (45 s).** "Nothing was injected, but it still found the login failure and the silence that followed."
4. **Switch to HDFS (90 s).** Run it, Next alert: "10 pieces of data look unhealthy within their first minute." Then Show how it ended.
5. **Results page, scores (45 s).** Recall, precision, judge scores and what the judge caught.
6. **Close (15 s).** "Tomorrow the other agents read these alerts to correlate, predict and recommend."

**Before presenting:** run each dataset once, so the explanations are saved and appear even if the internet is slow.

---

## 10. Likely questions

**Is this really an agent or just a script?**
It is a LangGraph workflow that checks, decides, explains and verifies its own output. The decisions are deliberately made by rules and models, so they can be explained and repeated.

**What does the AI actually do?**
It turns a finding into a short explanation with a next step. It does not decide whether something is wrong.

**How do you stop it making things up?**
Every number it writes must exist in the logs, every proof line must be real, and a judge grades the text.

**What are your early warning signals?**
A VM not started after 16.3 seconds; a block without 3 copies after 210 seconds; the early model's verdict at 60 seconds; and traffic dropping close to zero.

**How do you tell a normal spike from a real problem?**
A single weak signal is set aside. A VM incident needs both checks to agree, or an extreme delay. In storage, fewer than 10 blocks is not raised.

**Why two datasets?**
They fail differently: one gets slow, the other goes missing. The same five steps handle both.

**Which model is best?**
The full model is the most accurate, but it answers late. The early model is less accurate and answers in time to act.

**Could it work on live logs?**
The checks only use past information, so the design allows it. We have not built or tested live streaming.

**What happens next?**
Correlation, prediction, recommendation and advisor agents use these alerts as input.

---

## 11. Words to know

- **Agent:** a program that takes input, decides on steps and produces a result with reasons.
- **LangGraph:** a tool for building an agent as connected steps.
- **VM:** a virtual computer inside a bigger one.
- **Block:** a piece of a file in HDFS.
- **Recall:** of all real failures, how many we flagged.
- **Precision:** of everything we flagged, how much really failed.
- **F1:** one score that balances precision and recall.
- **CatBoost:** a model that learns from examples marked failed or healthy.
- **Isolation Forest:** a model that learns "normal" and flags what looks unusual, without labels.
- **Grounded:** every claim is supported by the logs.
