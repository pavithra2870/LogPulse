# LogPulse: Milestone 1 speaking guide

The judges will ask: **"Show us how you explored the logs, what key patterns you found, and what early signals indicate risk."**

## The 30-second answer

> "We analysed 11.4 million log lines from two real systems: a cloud and a storage cluster. Our main lesson is that **the loudest signal is usually the wrong one.** In the cloud, the run with failures had zero error lines. The failures only showed up as slow timing. In the storage cluster, 98% of the warnings were a false alarm. So we stopped counting errors and looked for what was slow, missing or unusual. Simple rules then caught all 4 cloud failures and all 6,668 storage failures in our test half."

## Numbers to remember

| | OpenStack | HDFS |
|---|---|---|
| What it is | Cloud that runs virtual machines (VMs) | Storage system across many servers |
| Log lines | **207,820** | **11,175,629** |
| Time covered | 29.5 hours, in 3 runs (May 2017) | 38.7 hours (Nov 2008) |
| What we track | 2,069 VMs | 575,061 blocks on 203 servers |
| Real failures | **4 VMs** | **16,838 blocks (2.9%)** |
| Event types | 51 | 29 |
| Best rule | A boot step is too slow | Risky event, or missing copies |
| Failures caught | **4 of 4** | **6,668 of 6,668** (test half) |
| Alarms that were real | 4 of 5 (80%) | 80% |
| Data checks passed | 20 of 20 | 9 of 9 |

---

## 1. The pipeline

Both datasets go through the same six steps.

1. **Collect.** Load the full raw logs. The HDFS log is 1.5 GB, so we read it line by line instead of loading it all into memory. It takes about 2 minutes.
2. **Parse.** Split each line into time, level, service and event type. An event type is the message with its changing parts removed: "Received block 123" and "Received block 456" are the same event. No line failed to parse in either dataset.
3. **Group.** One log line means little. In OpenStack we join all lines about the same VM. In HDFS we join all lines about the same block.
4. **Measure.** How long did each step take? How many copies were confirmed? How busy was each minute?
5. **Detect.** Flag what is far from normal, and keep the log lines as proof.
6. **Check.** Compare our counts with the published ones, so we know nothing was lost.

---

## 2. OpenStack findings

**Background:** OpenStack creates and deletes VMs. We have two normal runs (27.2 hours together) and one 2.3-hour run where failures were added on purpose.

### Finding 1: Failures slow down one exact step
- The step is **creating the disk image and starting the VM**.
- Normal: **13.1 seconds**. The slowest of 1,868 normal VMs took **15.3 seconds**.
- The 4 failed VMs: **22.4, 25.2, 34.6 and 44.5 seconds**. The worst is 3.4 times slower.
- Every other step was normal.
- **What it means:** look at disk image creation and VM start-up first, not the network or scheduling.

### Finding 2: The failure run has zero errors
- Errors in the failure run: **0**. Errors in the normal runs: **196 lines**.
- Warnings are 1.5% of lines in both.
- **What it means:** an error counter would miss every failure, and raise alarms on the healthy runs.

### Finding 3: Our timing rule caught all 4 failures
- 5 alarms, 4 of them confirmed failures.
- The fifth VM took **19.8 seconds**, slower than every normal VM. It started at 21:44, between two confirmed failures (21:42 and 21:46). It may be a real failure nobody labelled.
- The failures come in two groups: 21:07 to 21:09, and 21:42 to 21:47.

### Finding 4: The cloud went silent for 5.6 hours
- On 17 May at 06:25 the login service failed.
- From the next minute, API requests fell from **68 to 0.2 per minute**. New VMs went from 1.4 per minute to **zero**, until the log ends.
- No error reported it. The sign was missing traffic.
- **Be honest:** the test workload may simply have stopped. The logs alone can't tell us.

### Finding 5: The login service fails at 06:25 on both days
- Each time, the API could not check logins and returned error 503.
- On 17 May, slow requests (p95) rose from **0.37 to 2.24 seconds**. On 16 May they did not.
- **Our guess:** a daily scheduled job. If so, it is predictable.

### Finding 6: Most of the noise is harmless
- **98%** of warnings (3,059 of 3,118) are one message, "Unknown base file", at the same rate in every run.
- The 196 error lines are only **12 incidents**. Eight are the same cleanup job crashing, at 24 lines each.

### Finding 7: The labels can mislead
- Some benchmarks mark all **198** VMs in the failure run as failed. Only **4** are confirmed.
- With 198 labels, a model that detects *nothing* scores **90.4% accuracy**. With 4 labels it scores **99.8%**.
- **What it means:** ask for recall and precision, not accuracy.

---

## 3. HDFS findings

**Background:** HDFS cuts files into blocks and keeps **3 copies** of each block on different servers. If a block doesn't get its copies, data is at risk.

### Finding 1: Four servers stand out

| Server | Writes that belong to failed blocks |
|---|---|
| 10.251.39.160 | **21.9%** |
| 10.251.106.10 | **18.0%** |
| 10.251.123.33 | **12.5%** |
| 10.251.107.50 | **10.0%** |
| Average server | 2.7% |

- They are 2% of the servers, but are involved in **16% of all failures** (2,712 blocks).
- Their trouble comes at different times. For example, 10.251.106.10 was worst overnight on 9 to 10 November, and 10.251.107.50 early on 11 November.
- **Be honest:** each block uses 3 servers, so this shows where to look first. It does not prove the cause.

### Finding 2: The biggest spike was harmless
- 10 November, 10:30: **644,359 lines in 10 minutes**, 8.5 times the usual. **94% were routine deletes.**
- The real problem came in the **next** 10 minutes. Volume was back near normal at 87,626 lines, but **1,471** were problem events.
- **What it means:** judge problems *per line*, not total volume. This answers the judges' scenario "normal spikes vs real anomalies".

### Finding 3: The most common warning is a false alarm
- "Exception while serving" is **98%** of all warnings (356,207 lines).
- It appears in **22.6%** of healthy blocks and only **18.9%** of failed ones.

### Finding 4: Some blocks fail silently
- **2,950** blocks started writing, then stopped, with no error.
- Every one of the **558,223** healthy blocks confirmed exactly 3 received copies. Missing copies is a perfect failure sign in this data.
- **Early signal:** a healthy block gets its 3 copies in about **37 seconds**, and 99.9% do within **199 seconds**. No third copy after 199 seconds means raise an alert.

### Finding 5: How blocks fail

| Failure type | Failed blocks | What happened |
|---|---|---|
| Delete error | 5,122 (30%) | Server told to delete a block it no longer had |
| Write exception | 3,308 (20%) | Error while writing; mostly "could not read from stream" |
| Write never finished | 2,950 (18%) | Started, then went quiet |
| Extra copying | 2,786 (17%) | Block had to be copied again |
| Duplicate or orphan copy | 2,192 (13%) | A copy the system did not expect |
| Empty packet | 480 (3%) | Nothing arrived during the write |

### Finding 6: Two rules catch the failures
We learned from the first half of the blocks and tested on the second half.

| Rule | Failures caught | Alarms that were real |
|---|---|---|
| Call everything healthy | 0% (but 97.7% accuracy!) | none |
| Fewer than 3 copies | 36.3% | 100% |
| Risky event seen | 83.4% | 77.2% |
| **Both together** | **100%** | **80.2%** |

- A "risky event" is one where at least half the blocks that logged it had failed.
- The false alarms are 1,646 healthy blocks, about 0.6% of the healthy blocks tested.

---

## 4. What both datasets teach us

1. **Loud does not mean broken.** The top warning was noise in both systems.
2. **Silence is a signal.** Missing copies, missing traffic and long gaps found problems that errors missed.
3. **Grouping is the key step.** Single lines look fine. The story of one VM or one block shows the failure.
4. **Accuracy is a trap** when failures are rare.

---

### Other checks from the Day 1 slide

The slide also lists these. Most turned out normal, which is useful: it tells us what did **not** cause the failures.

| Check | OpenStack | HDFS |
|---|---|---|
| **Log format** | Plain text, one event per line, from 3 services | Plain text, one event per line, from 203 servers |
| **Error rate** | Normal run 1: 0.05% of lines. Normal run 2: 0.12%. **Failure run: 0%** | No ERROR lines. 3.2% of lines are warnings, almost all one false alarm |
| **Slow requests** | 20 took over 1 second, all in normal run 2. None in the failure run | Response times are not logged |
| **Timeouts** | No timeout messages | 163 lines out of 11.2 million |
| **Restarts** | No restart messages | We did not study restarts |
| **CPU and memory** | Reserved amounts only: at most **4% of memory** and **1 of 16 CPUs**, the same in every run | Not in the logs |

**What it means:** in OpenStack, the failures were not caused by running out of reserved memory or CPU, and they did not slow down the API. That leaves the disk image and VM start step.

**If asked about CPU and memory, say:** "We have reserved CPU and memory for OpenStack, and it stayed low. Neither dataset has live usage."

### How we read a log line

Be ready to explain this with the Log format page.

1. **Start with raw text:** time, level, component, ID and message, all in one line.
2. **Split it into columns,** so we can search and count.
3. **Add an event type,** which is the message without its changing numbers.
4. **Group by ID.** About 25 lines make one VM's story. About 19 lines make one block's story.

---

## 5. Funnel analysis

**Funnel 1: from all logs to real failures.** It shows how much reading we save an engineer.

| OpenStack | Count | | HDFS | Count |
|---|---|---|---|---|
| All log lines | 207,820 | | All log lines | 11,175,629 |
| Lines about a VM | 51,553 | | Blocks | 575,061 |
| VMs | 2,069 | | Blocks flagged | 18,848 |
| VMs flagged as slow | 5 | | Real failures | 16,838 |
| Confirmed failures | 4 | | | |

In HDFS, 89% of all alarms were real. In the test half alone it is 80%. **Quote 80%, because it is the fairer number.**

**Funnel 2: where things drop out.** This is the interesting one, because the two systems fail in opposite ways.

- **OpenStack: nothing drops out.** Of 2,069 VMs, 2,062 finish every stage. All 4 failed VMs finish too. They are **slow, not stuck**, so counting finished VMs would miss them. We had to measure time.
- **HDFS: 37% of failures drop out while writing.**

| Stage | Failed blocks left | Why they were lost |
|---|---|---|
| All failed blocks | 16,838 | |
| 2nd copy started | 13,882 | 2,956 went quiet after the first copy |
| 3rd copy started | 10,647 | 3,235 lost, nearly all with a write exception |
| All 3 copies received | 10,594 | Only 53 lost here |
| No risky event later | 0 | The other 10,594 hit trouble later, when deleting, copying or reporting |

All 558,223 healthy blocks get past the writing stages. So **a missing copy is an early sign**.

**One line to say:** "OpenStack failures are slow, HDFS failures go missing. One needs a clock, the other needs a checklist."

---

## 6. Mistakes we made, and what we learned

| Mistake | How we fixed it | Lesson |
|---|---|---|
| Nearly used the 198 noisy labels | Checked timings; only 4 are confirmed | Check labels before training |
| Trusted a 95% accuracy score | Compared it with a model that does nothing (90.4%) | Always have a baseline |
| First timing rule gave 44 false alarms | One step takes only 0.04 seconds, so tiny changes looked huge. We stopped scoring it | Very stable numbers make jumpy alarms |
| Only looked for spikes going up | Saw the 5.6-hour drop on a chart and added a "traffic stopped" rule | Look at the charts, not only the rules |
| First HDFS spike rule flagged almost every busy period (104 time slots) | Switched to problems per line; now 2 | Compare with traffic |
| First HDFS rule caught only 71% | It missed delete errors. We changed how it picks risky events | Look at what you missed |
| Parser mixed up 38 of 11 million lines | Comparing with published counts exposed it | Check against a second source |
| Started with a 100,000-line HDFS sample | It covered only 26 minutes, so we moved to the full log | Check the time range first |
| Tried "unusual order of events" to find bad VMs | 11 flags, none a confirmed failure; most were cut off where a log starts or ends | Some ideas fail, and that's fine |

---

## 7. Limits to admit if asked

- **We detect failures; we don't predict them yet.** The HDFS rules see a block's whole history. Prediction is Day 2.
- **Our scores are optimistic.** We improved rules after seeing early results, so this was not a fully blind test.
- **HDFS labels came from hand-written rules on these same logs,** so high scores are easier here than on a live system.
- **OpenStack has only 4 confirmed failures.** That is too few to promise the same result elsewhere.
- **We don't have live CPU or memory usage.** OpenStack does log how much is *reserved*: at most 4% of memory and 1 of 16 CPUs, the same in every run. So the server had not run out of either. HDFS has none.

---

## 8. Demo order (about 4 minutes)

1. **Pipeline, then Log format (45 s).** "Six steps, same for both systems. Here is one raw log line, and how we split it into columns."
2. **OpenStack, Overview (30 s).** "208 thousand lines, 2,069 VMs, 4 real failures."
3. **OpenStack, Early anomalies (60 s).** Point at the dots. "Everything normal sits at 13 seconds. These five don't." Then show the log with the **44.5-second gap**.
4. **Switch to HDFS, Overview (30 s).** "Same method, 11 million lines."
5. **HDFS, Explore logs (30 s).** Point at the tallest spike. "Biggest spike, but harmless. The red dot right after it is the real problem."
6. **HDFS, Funnel, then DataNodes (30 s).** "OpenStack failures are slow. HDFS failures go missing." Then: "If you can check only four servers, check these."
7. **Close (30 s).** "Errors shout, but failures are often silent. Tomorrow we use these signals to predict."

---

## 9. Likely questions

**Why these two datasets?**
OpenStack has clear timing and injected failures. HDFS has scale and 16,838 labelled failures. Together they show the method works on different systems.

**How did you decide what is normal?**
In OpenStack, from the two normal runs only. In HDFS, from the first half of the blocks.

**Why not use deep learning now?**
Simple rules come first. They can be explained, and any model we train must beat them.

**How do you know your data is right?**
29 automatic checks. For HDFS, our count of all 29 event types matches the published table exactly, across 11 million lines.

**How do you tell a normal spike from a real one?**
We compare problems with traffic. The 644,359-line spike was 94% deletes, so it was not flagged.

**What are the early warning signs?**
A VM boot step past 15.3 seconds, a block without 3 copies after 199 seconds, traffic dropping to near zero, and problem events rising faster than traffic.

**Can it work live?**
The rules are simple enough. Today we use historical logs, because live integration is out of scope.

**What is next?**
Correlate events, predict failures and recommend actions.

---

## 10. Words to know

- **VM:** a virtual computer running inside a bigger one.
- **Block:** a piece of a file in HDFS. **DataNode:** a server that stores blocks.
- **Recall:** of all real failures, how many we caught.
- **Precision:** of all our alarms, how many were real.
- **Accuracy:** how often we were right overall. Misleading when failures are rare.
- **p95:** 95% of requests were faster than this.
- **Baseline:** what normal looks like, or the simplest method to beat.
