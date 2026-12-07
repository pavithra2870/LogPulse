# Agent 1: Log Analysis Agent, results

## What it does (one sentence)

It reads logs in time order, raises an alert as a problem shows up, explains it in plain English, and proves it with real log lines.

## How it works

**Code finds the problems. AI only explains them.** It is built with LangGraph in five steps.

| Step | OpenStack (cloud) | HDFS (storage) |
|---|---|---|
| 1 Load | Parsed logs of one run | The last 20% of the log, never seen by the models |
| 2 Check (two in parallel) | VM checks and system checks | Live rules and the early model |
| 3 Decide | Keep real incidents, group similar VMs | Group problems into bursts, full model confirms |
| 4 Explain | AI writes what happened, the possible cause and the next step | Same |
| 5 Verify | Every number and log line must be real | Same |

## What it found

### OpenStack, failure run
- **One incident: 5 VMs slow to start** (19.8 to 44.5 seconds; normal is 13.1).
- **4 of the 4 real failures** are in it, plus 1 VM that is not labelled.
- It warned **10 to 34 seconds before the VM was ready** (typically 15).

### OpenStack, normal runs
- Login service failure on both days.
- The cloud going quiet after the second failure.
- Slow API requests, and a cleanup job that keeps crashing.
- **No VM alarms.** These system alerts have no labels, so they are not scored.

### HDFS, test period (11 November, 07:42 to 11:17)
- **19 alerts** from 2,163,436 log lines and 115,013 blocks.

| Alert type | Blocks | Really failed | Precision |
|---|---|---|---|
| New data likely to fail (early model) | 1,452 | 1,384 | 95.3% |
| Backup copies missing | 1,073 | 1,034 | 96.4% |
| Errors while saving data | 571 | 571 | 100% |
| Delete failed, data not found | 247 | 247 | 100% |
| Extra copies nobody expected | 177 | 177 | 100% |
| Empty data received | 152 | 152 | 100% |

One block can appear in more than one type.

## How we evaluated it

We built our own evaluation with four questions.

### 1. Does it find the failures?

| | Precision | Recall | F1 |
|---|---|---|---|
| OpenStack (VMs) | 80% | 100% | 0.89 |
| HDFS (blocks) | 93.8% | 97.2% | 0.955 |

Precision: of what we flagged, how much really failed. Recall: of all real failures, how many we flagged.

### 2. Does it warn early?

| Model (HDFS) | Precision | Recall | False alarms |
|---|---|---|---|
| **Early: first 60 seconds** | **95.3%** | **82.4%** | 68 |
| Full: whole history | 99.9% | 95.8% | 2 |
| Isolation Forest (no labels) | 74.7% | 62.3% | 355 |

- Of the 1,384 failures the early model flagged, **492 were flagged before any rule noticed them**, at least 150 seconds ahead. 29 were never caught by a rule.
- The other 863 had already tripped a rule by the 60-second mark.

### 3. Can we trust the explanations?
- **26 of 26** passed the number check (no made-up numbers).
- Every alert is backed by real log lines.
- A second AI model (a different family from the writer) graded all 26:

| Score out of 5 | Average | Scored 4 or 5 |
|---|---|---|
| Grounded in the logs | 4.58 | 25 of 26 |
| Useful next step | 4.23 | 23 of 26 |
| Clear English | 4.96 | 26 of 26 |

- **It caught real weaknesses:** one explanation mentioned errors that were not in its log lines, and two next steps were weak.

### 4. Is it reliable and fast?
- Running it twice gives **the same alerts**.
- Detection takes about **3 to 6 seconds** per run.
- The AI wrote 26 explanations in **8 seconds**.
- On 1,314 normal VMs it had not learned from: **0 false alarms**.

## Limits to admit if asked
- These are **replays of past logs**, not a live system.
- OpenStack has only **4 real failures**, too few to promise the same elsewhere.
- HDFS labels were made by rules on these same logs, so **a live system would likely score lower**.
- An AI judging an AI is a guide, not proof.
- We tuned settings while seeing results, so this was not a fully blind test.

## Questions the judges may ask

**Why not let the AI read all the logs?**
Too slow and costly, and it can invent things. Rules and models decide; the AI only explains.

**How do you stop it making things up?**
Every number in the text must exist in the logs, or we use a rule-written explanation instead.

**Why your own evaluation and not a library?**
Most of the agent is rules and models, which need precision and recall. Only the text needs a judge.

**What comes next?**
These alerts feed the correlation, prediction, recommendation and advisor agents.
