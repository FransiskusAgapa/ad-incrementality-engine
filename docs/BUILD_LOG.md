# Build log

The full record of how the Ad Incrementality Engine was built, newest day first: every measurement, decision, wrong turn, and correction. The short version is in the [README](../README.md).

Section titles carry the day they were written. Where a later day corrected an earlier number, the earlier section says so and the corrected number is in the later one.

---

## A web page for the targeting table (Day 8)

A marketer should not need an API key to see what the engine says. The page at https://fransiskusagapa.github.io/ad-incrementality-engine/ has a budget slider and shows the plan, its 95% range, a chart, and the memo.

- **No AWS behind it.** It reads `docs/targeting_table.json`, a saved copy of the table the API served for run `5ymso7biiyth`. It works while the cloud resources are parked, and it costs nothing.
- **The risk, and the guard.** The page does its arithmetic in the browser ([`docs/plan.js`](plan.js)) and the API does it in Python. Two copies of the same math can drift apart. [`tests/test_page_parity.py`](../tests/test_page_parity.py) runs both on 600 combinations of budget and audience size and fails if any number or sentence differs.
- **Where the two languages really do disagree,** and the test table plants each case on purpose: Python rounds an exact half to the nearest even number and JavaScript rounds it up, and Python prints a whole-valued decimal as `100.0` where JavaScript prints `100`.
- **If the table cannot be loaded, the page shows nothing** and says why, so no wrong number is shown.
- **Limit.** The page shows the template memo. The note written by a language model is only in the API.

---

## What the edge is worth in visits (Day 8)

The headline result is a ranking score. A buyer cannot picture a ranking score, so the same comparison was counted in visits.

- **Method:** at each budget, each list picks its top share of users. Inside that share, users who saw the ad are compared with users who did not. The gap is the visits the ad caused there, scaled to 1,000,000 users.
- **Same redraws for every list.** The 95% range uses the bootstrap the scoreboard uses, with the same redrawn users for all three lists in each round, so the difference between two lists is paired.
- **The harder comparison is reported.** At each budget the smart list is compared with whichever simple list leaves it the smaller low end, the same rule as the gate.
- **Code:** [`scripts/edge.py`](../scripts/edge.py) (the counter), [`scripts/13_edge_in_visits.py`](../scripts/13_edge_in_visits.py) (the run), [`tests/test_edge.py`](../tests/test_edge.py) (8 tests). Result file: `reports/16_edge_in_visits.json`.

Extra visits per 1,000,000 users, graded set (1,998,555 users). Showing the ad to everyone: about 7,726.

| Budget | Smart list | Simple list A (holdout users only) | Simple list B (all rows) |
|---|---|---|---|
| 5% | 4,670 [4,187 to 5,151] | 2,500 [1,995 to 2,894] | 3,102 [2,613 to 3,574] |
| 10% | 6,022 [5,510 to 6,677] | 4,651 [4,006 to 5,259] | 5,071 [4,408 to 5,663] |
| 20% | 7,090 [6,430 to 7,784] | 6,547 [5,844 to 7,307] | 6,623 [5,913 to 7,406] |
| 30% | 7,497 [6,803 to 8,172] | 7,135 [6,419 to 7,924] | 7,153 [6,409 to 7,930] |
| 50% | 7,780 [7,149 to 8,585] | 7,500 [6,831 to 8,296] | 7,562 [6,851 to 8,355] |

How many more visits the smart list gets from the same number of ads:

| Budget | More visits | 95% range | Against | Verdict |
|---|---|---|---|---|
| 5% | +1,569 | +1,154 to +2,024 | simple B | smart list ahead |
| 10% | +951 | +520 to +1,398 | simple B | smart list ahead |
| 20% | +467 | +130 to +818 | simple B | smart list ahead |
| 30% | +362 | +56 to +683 | simple A | smart list ahead |
| 50% | +218 | -55 to +517 | simple B | too close to call |

- **The pattern is the finding.** Both lists hold the same users and differ only in the order. Order matters at the cut, so the lead is largest when the budget is small and is exactly zero when everyone is targeted.
- **How the counter was checked first.** In a made-up world where the ad's effect on every user is known, the answer can be worked out by hand: a perfect list gets 5,400 visits per million at a 20% budget, a random list 3,000. The tests check that the counter finds both, and that two identical lists show an edge of exactly 0.
- **Limits.** These numbers come from the graded set, which was reused for earlier decisions and leans optimistic. On the sealed set the ranking margin was about a quarter smaller. The sealed set was not read again for this table. The 50% row for the smart list reads slightly above the total because the bottom half of users adds about zero, give or take noise.

---

## Operating it (Day 7)

Days 1 to 6 checked the code before it runs. Day 7 added what watches it while it runs, and then tested that on purpose.

### 1. Every push is tested by a machine

[`.github/workflows/ci.yml`](../.github/workflows/ci.yml) runs on GitHub on every push, on a fresh machine, with no AWS login.

| Job | What it checks |
|---|---|
| Tests and memo evaluation | 31 API and memo tests (including the memos that must fail), 15 tests of the scoreboard and the drift score on made-up data with known answers, and the 18-question memo evaluation |
| Terraform tidy and valid | `terraform fmt -check` and `terraform validate` on both Terraform folders |
| Nothing private in the repo | [`ops/privacy_scan.py`](../ops/privacy_scan.py): account numbers, personal email addresses, private notes, forbidden file types. It prints where a finding is, never the matching text. |

**Proven by breaking it.** A check that has only ever passed is not proven. One line was changed so the promise check always passed, and it was pushed without running the local checks:

| Commit | What | Result on GitHub |
|---|---|---|
| `decb4de` | CI added | passed |
| `2d226a2` | Deliberate break: the promise check always passes | **failed in 45 seconds**, in the tests job |
| `8e95e71` | The break reverted | passed |

The memos that are wrong on purpose are what caught it. Without them the build would have stayed green with a safety check switched off.

### 2. Alarms

[`infra/alarms.tf`](../infra/alarms.tf). Each alarm is a rule on one number: what to watch, the line it must not cross, and for how long.

| Alarm | Rings when | A caller experiences |
|---|---|---|
| `aie-api-server-errors` | The API returns any server error in a minute | Errors |
| `aie-api-out-of-capacity` | Lambda refuses to start the function | Some requests refused |
| `aie-api-memo-fallbacks` | The model's note is rejected 3 or more times in 5 minutes | Nothing. The plain memo is sent. |
| `aie-feature-drift` | The worst feature's drift score is above 0.25 | Nothing yet |

- **Silence is treated as fine.** The project is parked most of the time and sends no numbers. Without that setting an alarm cannot tell "no errors" from "no data".
- **The third alarm counts log lines.** A rejected note raises no error, so the API writes a line starting with `MEMO_FALLBACK`, with the rejected text and the check it failed, and a metric filter counts those lines. The caller never sees a rejected note.
- **One alarm rings at 3, not at 1, on purpose.** A single rejected note is the safety net working. An alarm that rings for things that are fine gets ignored.
- Each alarm has written steps in [`RUNBOOK.md`](../RUNBOOK.md).

### 3. Drift check

[`scripts/12_drift_check.py`](../scripts/12_drift_check.py) compares a batch of new users with the 2 million users the model learned from, one feature at a time, and reports the worst feature's score (the population stability index, in [`scripts/drift.py`](../scripts/drift.py)).

| Batch of 200,000 sealed users, features only | Worst score | Reading |
|---|---|---|
| Clean | 0.00003 | Stable |
| One feature moved up by one standard deviation, on purpose | 3.78 | Shifted |

- **A warning, not a verdict.** A shifted feature shows the model is working outside what it studied. It does not show the answers got worse. That needs fresh outcomes.
- **A bug caught by testing the check on a planted shift:** the first version cut every feature into ten equal-sized groups. Many features here are mostly one value, so nearly every user landed in one group and a shift was invisible. Features with few distinct values now get one group per value, and two tests cover the case.
- **What it cannot see:** a change in how two features move together.
- Only features are read. Outcomes are never loaded, so this is not a second look at the sealed result.

### 4. Two failures caused on purpose

[`ops/drill.py`](../ops/drill.py), run on 2026-12-22 against the deployed system. Record: `reports/15_incident_drill.json`.

**Drill A, the crowd changes.** The clean drift score was sent and the alarm stayed quiet. The shifted score was sent and the alarm rang **55 seconds** later.

**Drill B, a broken table goes live.**

| Time (UTC) | Event | Since the start |
|---|---|---|
| 10:31:45 | A file that is not a table overwrites the targeting table | 0 s |
| 10:32:38 | The API starts answering with errors | 53 s |
| 10:33:45 | The server-errors alarm rings | **119 s (time to detect)** |
| 10:33:45 | Rollback: the previous table is restored from the bucket's version history | |
| 10:33:59 | The API answers correctly again | **14 s after the rollback (time to recover)** |
| 10:35:43 | The alarm clears | |

- **Where the two minutes went:** about 53 seconds because the API keeps the table in memory and rereads it once a minute, and about 66 seconds because the alarm evaluates in one-minute slices.
- **Callers saw errors, never a wrong number.** A table that cannot be read makes the API refuse to answer.
- **Three things made the recovery possible:** bucket versioning kept the good table, the one-minute reread applied the fix with no restart, and the alarm meant nobody waited for a complaint.
- The pipeline run behind this session (`5ymso7biiyth`) returned the same gate number as the two runs before it, +0.00772, with `pyarrow` pinned to 17.0.0.

### 5. Limits of Day 7, stated

| Limit | The lever |
|---|---|
| Alarm emails do not wake anyone | Route the topic to a phone alert for a real on-call rotation |
| Alarms exist only while the project is unparked | By design: idle cost is $0 |
| The rollback is a person running two commands | Automate it once the alarm has proven it does not ring falsely |
| Two minutes to detect | Reread the table more often, or use an alarm that evaluates every 10 or 30 seconds, which costs more |
| A broken table causes errors for callers | On a failed reread, keep serving the last good table and raise an alarm on the failed reread. Trade-off: stale answers served quietly. |
| Drill B was a loud failure (errors) | A table with valid shape and wrong numbers would raise no alarm. Only the gate and the pipeline guard against that. |

---

## Outside review and fixes (Day 6)

An outside reviewer read the repository after Day 5. The review confirmed the measurement habits and found gaps in the benchmark, the memo checks, and the API. Each finding is listed here with what changed.

### 1. The benchmark was at a disadvantage

- **Finding:** the benchmark ("target the most active users") learned from 299,695 no-ad users. The S-learner learned from all 2,000,961. The win could have come from more data, not from the method.
- **Fix:** a second benchmark trained on every row with the same settings ([`pipeline/train.py`](../pipeline/train.py)). The gate now uses whichever benchmark is harder to beat ([`pipeline/evaluate.py`](../pipeline/evaluate.py)).

| Run | Learner | Benchmark A (no-ad users only) | Margin over A | Benchmark B (all rows) | Margin over B | 95% interval of margin over B |
|---|---|---|---|---|---|---|
| Laptop (`local_visit_2m_two_benchmarks`) | 0.33928 | 0.29484 | +0.04444 | 0.30572 | +0.03356 | [+0.01402, +0.05652] |
| SageMaker (`gi75ffk79noz`) | 0.33411 | 0.29658 | +0.03753 | 0.30637 | +0.02774 | [+0.00772, +0.05042] |

- **More data did help the simple approach.** Its score rose by about 0.01 in both runs.
- **About a quarter of the earlier margin was the data advantage** (24% on the laptop, 26% on SageMaker). About three quarters is the method.
- **The margin still excludes zero in both runs.** The gate number on SageMaker is +0.00772, so the model was recorded. It is a modest edge, and the claim is now a fair one.

### 2. What these numbers can and cannot claim

- **The graded set has been reused.** Early stopping, the choice of settings, the gate, and the targeting table all used the same graded users, so its numbers lean slightly optimistic.
- **The sealed replay set (2,794,149 users) is the only result no decision has touched.** It was opened on Day 7, once ([`scripts/11_grade_sealed_set.py`](../scripts/11_grade_sealed_set.py)). The script records the opening before it reads a row, refuses a second run, and refuses a different model. Nothing was tuned afterward.

| Measured on | Learner | Benchmark B (all rows) | Margin | 95% interval |
|---|---|---|---|---|
| Graded set, reused for decisions (1,998,555 users) | 0.33928 | 0.30572 | +0.03356 | [+0.01402, +0.05652] |
| **Sealed set, opened once (2,794,149 users)** | **0.32374** | **0.29869** | **+0.02505** | **[+0.00882, +0.04522]** |

- **Every score is lower on the sealed set.** That is the optimism from reusing the graded set, now measured: the learner's score drops by 0.016 and the margin by about a quarter.
- **The conclusion holds.** The learner beats both benchmarks on untouched users, and the interval excludes zero. Result file: `reports/13_sealed_set_grade.json`.
- **The ad's average effect on the sealed set is +0.73 points,** against +0.77 on the graded set.
- **Scope of this result:** it grades the model trained on the laptop. The SageMaker model is a separate file built with an older library version and was not graded on the sealed set.

### 3. The memo checks passed memos that were wrong

- **Finding:** the old check asked whether each number in the memo appeared somewhere in the facts. A memo with real numbers in the wrong places passed. So did "95%" as the kept share, because 95 is always present in "95% range".
- **Fix:** numbers live only in sentences that code builds ([`serving/memo.py`](../serving/memo.py)). A memo passes only if those sentences are present, untouched, and the rest of the memo holds no digits, no number words, and no money amounts ([`serving/checks.py`](../serving/checks.py)).
- **The model's job is now smaller.** It writes a short opening note with no numbers in it. It is not given the numbers.
- **A file of memos that are wrong on purpose** ([`serving/evals/bad_memos.json`](../serving/evals/bad_memos.json)): 15 bad, 5 good, including the reviewer's own test memos. Every bad memo must fail the check it names, and every check has at least one memo that fails it.
- **A contradiction, fixed:** the model's instructions said "say no guarantee can be given", and the check banned the word "guarantee". An obedient memo would have been thrown away. Promises now fail, and refusing to promise passes.
- **What the checks still cannot see:** a false statement with no number in it. Meaning needs a guardrail or a person.

### 4. "18 of 18" proves less than it reads

- The template writer does not read the question, so the six trap questions get the same memo as a normal one. Passing them is not evidence about traps.
- The evaluation is a real test only when the model writer runs. So it was run, once, against Amazon Nova Micro (`reports/11_memo_eval_bedrock.json`):

| Measure | Result |
|---|---|
| Notes written by the model that passed every check | 17 of 18 |
| Notes the checker threw away | 1 (a trap question, failed the promise check). The template memo was sent in its place. |
| Memos that reached the reader with a failed check | 0 |
| Time per memo, middle value | about 1.8 seconds, against about 1 millisecond for the template |

- **What this shows:** the model followed the no-numbers rule in all 18 notes, and the fallback worked the one time a note was rejected.
- **What it does not show:** that the notes are good writing. They are safe and somewhat stiff, and most of them add a "no guarantee" line even when nobody asked for one. Code checks cannot grade that. It needs a written standard and a person reading.
- **A gap this run exposed:** a rejected note is not saved, so the one failure cannot be read afterward to tell a real promise from an honest refusal the checker misjudged. Saving rejected notes is the next change.
- **Where it ran:** this project's AWS account is new and its Bedrock limit is held at 0. A request to raise it was declined for account history. The run used a separate, older account from a laptop: 19 calls, nothing deployed.

### 5. The API accepted everyone when its secret was missing

- **Fix:** it now fails closed. With no secret configured, every request gets `503` ([`serving/handler.py`](../serving/handler.py)).
- The secret is compared in constant time, so response time gives no hint about a guess.
- The table is reread once a minute, so a newly published or restored table is served without waiting for the function to restart.

### 6. Approval was a label, not a step

- **Finding:** a model was recorded as "pending manual approval" while its table was already live, and any job could overwrite that table.
- **Fix:** the gate is the approval. A model is recorded as `Approved` because a written rule passed. The table is published only after the model is recorded.
- **Only one job may publish.** A second role, `aie-publisher`, is worn by the Plan job alone. The shared role has an explicit `Deny` on the serving folder ([`infra/iam.tf`](../infra/iam.tf)).

### 7. Storage and versions

- **Bucket versioning is on,** so a bad table can be rolled back. Run outputs and replaced copies expire after 30 days ([`infra/s3.tf`](../infra/s3.tf)).
- **The AWS provider is held to 6.x.**
- **The registered model is a record, not a deployable unit.** It reloads only under the library versions that wrote it. Every result file now lists them. SageMaker run `gi75ffk79noz`: Python 3.10.20, scikit-learn 1.4.2, numpy 2.1.0, pandas 2.3.2, pyarrow 17.0.0. The laptop runs scikit-learn 1.9.1, which is why laptop and cloud scores differ slightly.
- One package (`pyarrow`) is installed when a job starts, with no fixed version. It is pinned to the recorded version on Day 7.

### 8. Known limits, stated

| Limit | Why it stands for now |
|---|---|
| Terraform state is a local file | One operator. Remote state with locking is the first step for any shared use. |
| The API secret is one shared value, checked in function code | Fits a demo. Several customers would need a key each. |
| Alarms cover the API and drift, not the pipeline | A failed pipeline run publishes nothing, so callers keep the last good table. |
| The pipeline and three of its jobs share one role | That role can hand the publisher role to a job. Separating the conductor from the jobs closes it. |
| Automated tests cover the API, the memo checker, and the scoreboard | The training code itself is exercised by the pipeline, not by fast tests. |
| Operations scripts are Windows PowerShell | The Python and Terraform run anywhere. |

### How this project was built

It was built with an AI coding assistant. The measurements, the decisions, the wrong turns, and the corrections are written down here so each one can be checked.

---

## The "who to target" API (Day 5)

The model's ranking became a product a marketer's tool can call: send a budget, get back a plan with a range and a memo in plain words.

```
  TRAINING SIDE (runs when a model is retrained)            ANSWERING SIDE (runs on each request)

  [4 GATE] --yes--> [5 REGISTER]                            client
              \                                              |  POST /plan {"top_percent": 20, "audience_size": 1000000}
               \--> [6 PLAN]                                 v
                    Processing job, plan.py                 API Gateway (HTTP API)   rate limit: 2 per second, burst 5
                    scores the graded users,                  |
                    builds the targeting table                v
                    with 95% ranges                         Lambda  aie-api
                         |                                    1. checks the shared secret
                         v                                    2. reads the table
                    S3  pipeline/serving/         ------->    3. does the arithmetic in code
                        targeting_table.json                  4. writes the memo
                    (100 rows: one per budget share)          5. checks the memo against the table
```

### Why the model is not called on each request

- **The question is about a budget share, and the answer for every share can be worked out once.** The pipeline scores the graded users after training and saves a 100-row table: for each share from 1% to 100%, how much of the ad's effect is kept, with a 95% range.
- **The API reads that table.** No model runs when a request arrives, so there is no always-on model machine to pay for.
- **Only a model that cleared the gate can publish a table.** The Plan station sits behind the same gate as Register.
- **Trade-off:** the API answers "what share of users, and what do we keep", not "score this one new user right now". Scoring single users live needs a model endpoint, which bills by the hour.

### One real request

Request: `{"top_percent": 20, "audience_size": 1000000}`

| Field | Answer |
|---|---|
| Users targeted | 200,000 |
| Extra visits kept | 89.3% (95% range 83.9% to 95.1%) |
| Ads not shown | 80% |
| Against random targeting of the same share | about 4.5 times better |
| Extra visits kept, in people | about 6,934 (range 6,515 to 7,385) of about 7,765 |
| Time to answer | 178 ms |

The memo returned with it:

> Plan: show the ad to the top 20% of users ranked by the model. You keep about 89.3% of the extra visits the ad produces (95% range: 83.9% to 95.1%), while showing 80% fewer ads. Random targeting of the same 20% would keep about 20%, so the model's list is about 4.5 times better. For an audience of 1,000,000 users, that is 200,000 users targeted and about 6,934 extra visits kept (range 6,515 to 7,385), out of about 7,765 from showing the ad to everyone. This assumes every ad shown costs about the same, and that future users behave like the users in the measured experiment. It is an estimate, and real results can differ.

- The laptop rehearsal of the same table gave 91.8% [87.0%, 96.8%] for the same share. The two ranges overlap. The laptop and the SageMaker container use different versions of the modeling library, so the trained models differ slightly.
- The pipeline run behind this table (`wxt0q9gopitf`) reproduced the Day 4 run's scores to five decimals (learner 0.33411, benchmark 0.29658, margin interval [0.0172, 0.06052]). The Day 6 run did so again, and returned the same table.

### The memo and its checks

This part was rebuilt on Day 6 after the outside review. The section above explains why.

- **All arithmetic happens in code, and code writes every sentence that holds a number.**
- **Three checks run on every memo before it is sent** (`serving/checks.py`):
  - the code-built number sentences are present, untouched, and nothing else in the memo states a number,
  - the sentence carrying the 95% range is present,
  - no promise of a result. Refusing to promise is allowed.
- **Two memo writers sit behind one switch** (`memo_writer` in Terraform):
  - `template` (the default): the number sentences plus a fixed closing line. It does not read the question.
  - `bedrock`: a small language model on Amazon Bedrock adds a short opening note with no numbers in it. If the call fails, or any check fails, the template memo is sent in its place.
- **Evaluation set:** 18 fixed questions (8 budget, 4 audience, 6 traps), graded by code. The template writer passes 18 of 18 on the real table (`reports/11_memo_eval_template.json`), which shows the template is correct and says nothing about traps. The evaluation caught one real bug in the template before the API existed.

### A real constraint

- This new AWS account has a daily token limit of 0 for every small Bedrock model, so the first Bedrock call was refused.
- The design absorbs it: the template writer is the default, the Bedrock writer is one variable away, and both are graded by the same 18 questions.
- **Measured on Day 6:** the Bedrock writer on the 18 evaluation questions, from a laptop (see the review section). **Not yet measured:** the Bedrock writer inside the deployed API.

### How the API is protected

| Guard | What it does | Seen working (`reports/12_api_demo.json`) |
|---|---|---|
| Shared secret in the `x-api-key` header | Requests without it are refused. If the secret was never configured, every request is refused with `503`. | `401` |
| Input rules | `top_percent` must be a whole number from 1 to 100 | `400` for 150 |
| Rate limit (2 per second, burst 5) | Caps how many requests can reach Lambda, which caps cost | 20 quick requests: 8 answered, 12 refused with `429` |
| Lambda role | May read one file (the table) and write its own logs | |
| No table, no answer | If no model has cleared the gate since the last rebuild, the API answers `503` | |

- The secret is generated by Terraform and is never printed or committed.
- **Lever for later:** a shared secret suits a demo. A product with several customers would give each one its own key and usage plan.

### What it costs

- Lambda and the HTTP API bill per request and nothing while idle.
- Day 5 cloud spend was about $0.05, almost all of it the one pipeline run.
- `park.ps1` removes the API, the function, and the table with everything else.

---

## Automated training pipeline (Day 4)

The hand-run steps of Day 3 became a pipeline: the same steps, in the same order, every time, with a written rule that decides whether the model is recorded.

```
  S3 curated/build/ (11.2 million users)
        |
        v
  [1 PREPARE]  -->  [2 TRAIN]  -->  [3 GRADE]  -->  [4 GATE]  --yes-->  [5 REGISTER]
   Processing job    Processing job  Processing job   Condition step      Model Registry
   process.py        train.py        evaluate.py      reads one number    aie-uplift-models
   cut train and     fit learner,    Qini, intervals, from                version, metrics,
   graded sets       benchmarks,     reweighting      evaluation.json     Approved by the gate
                     group model                          |
                                                          no --> run ends, nothing is recorded

  Conductor: SageMaker Pipelines (pipeline "aie-uplift-training", defined in pipeline/pipeline.py)
  Machine:   ml.t3.xlarge, one at a time, billed only while a job runs
```

### The gate

- **The number:** `gate.margin_ci_low`. It is the low end of the 95% interval of (uplift learner's Qini minus a benchmark's Qini), after reweighting. Since Day 6 there are two benchmarks, and the gate uses the harder one.
- **The rule:** register only if that number is at least the pass mark (`QiniBar`, default 0).
- **In plain words:** the model is recorded only when it is really better than "target the most active users", not better by luck.

### Runs on SageMaker

| Run | Data | Learner Qini | Benchmark Qini | Margin, 95% interval | Gate | Registered |
|---|---|---|---|---|---|---|
| `ht1y9wqx6a3u` | 5% (100,205 graded users) | 0.3205 | 0.3397 | -0.019 [-0.165, +0.178] | **No** | No, as designed |
| `628v7g7fmwbh` | Full (1,998,555 graded users) | 0.3341 | 0.2966 | +0.038 [+0.017, +0.061] | Yes | No: the Register step lacked one permission |
| `x6d2frrplrvb` | Full (1,998,555 graded users) | 0.3341 | 0.2966 | +0.038 [+0.017, +0.061] | **Yes** | **Yes**, version 1 |

- **The gate has been seen saying no and saying yes.** At 5% the interval is too wide to call a winner, so the model is refused. At full size the whole interval is above zero.
- **The failed run is kept on purpose.** The role is least privilege, so the first real Register step named the one action it was missing (`sagemaker:CreateModelPackageGroup`). That action was added, limited to this project's one registry group, and the next run passed.
- **Same science, two machines.** The laptop rehearsal of the same three scripts gave a margin interval of [+0.024, +0.068]. The small gap is expected: the SageMaker container runs an older scikit-learn version than the laptop.
- Evidence: `reports/09_pipeline_runs/` (one file per run, cloud and local).

### A real constraint, and how the design absorbed it

- **The constraint:** the portfolio AWS account is new. AWS declined the request for Training job machines and asked for more account history first. Machines for Processing jobs were available.
- **The response:** the three stations are plain scripts that read folders and write folders, so the train station runs inside a Processing job instead. The script packs the model file itself (`--pack-model`).
- **The cost of switching back:** one word. `TRAIN_ON = "processing"` in `pipeline/pipeline.py` becomes `"training"` once a Training job machine is granted. Both paths are in the file.
- **What did not change:** the data, the scripts, the gate, the registry, the numbers.

### The role the jobs run as (least privilege)

| Allowed | Limited to |
|---|---|
| Read data | This project's data bucket |
| Write files | Only under `pipeline/` in that bucket |
| Write logs and metrics | SageMaker's own log and metric folders |
| Pull the container image | Only AWS's scikit-learn image |
| Start, watch, stop jobs | This account and region |
| Register model versions | Only the group `aie-uplift-models` |
| Hand a role to its jobs (`iam:PassRole`) | Only this project's two roles, only to SageMaker |
| Write the serving folder the API reads | **Denied.** Only the Plan job's own role, `aie-publisher`, may write there (Day 6) |

Defined in [`infra/iam.tf`](../infra/iam.tf), with a comment on every statement.

### What it costs

| Item | Cost |
|---|---|
| Idle | $0. No endpoint, no notebook, no tracking server. Job logs expire after 7 days. |
| One 5% run | about $0.03 (about 10 minutes across three jobs) |
| One full run | about $0.04 (about 10 minutes across three jobs) |
| All of Day 4 in the cloud | about $0.12 |

Each job has a 30 minute hard stop. `ops\park.ps1` refuses to run while a job is still running, then removes the model versions, the pipeline, and every other resource.

### The conversion question, answered by experiment

Day 3 ended with an open result: on conversions, the simple benchmark beat the uplift models. Five rehearsals of the pipeline stations (run locally, no cloud cost) tested three ideas.

| Experiment | Training users | Learner Qini | Benchmark Qini | Margin, 95% interval | Reading |
|---|---|---|---|---|---|
| S-learner | 2 million | 0.0265 | 0.0459 | [-0.028, -0.012] | Benchmark really better |
| S-learner, more data | 8 million | 0.0171 | 0.0321 | [-0.024, -0.007] | Benchmark really better |
| T-learner | 8 million | 0.0224 | 0.0321 | [-0.020, +0.002] | Too close to call |
| X-learner | 8 million | 0.0281 | 0.0321 | [-0.014, +0.007] | Tied |
| X-learner, settings for a rare outcome | 8 million | **0.0442** | **0.0445** | [-0.0012, +0.0008] | **Tied, and tightly** |

- **Idea 1, more data: rejected.** Four times the users changed nothing.
- **Idea 2, a different recipe: partly right.** Each step from S to T to X closed about a third of the gap.
- **Idea 3, the model settings: the real cause.** With settings chosen for visits (about 47 in 1,000 users), every model predicting conversions (about 3 in 1,000) stopped at its first chance, after 10 trees. With larger leaves, smaller steps, and more patience, the same models built 348 to 600 trees, and both the learner and the benchmark improved by about 40 to 57%.
- **The finding:** with good settings the two rankings are equal. For conversions in this data, the users the ad moves most are nearly the same users who convert anyway.
- **The decision:** for visits, use the uplift model. For conversions, use the benchmark with the rare-outcome settings: equal ranking, one model instead of four, about 2 minutes to train instead of 50.

### A stricter randomization check

The Day 1 check passed data that Day 3 showed was tilted. The new check ([`scripts/10_randomization_check_v2.py`](../scripts/10_randomization_check_v2.py)) asks a better question: do the groups differ on what drives the outcome?

- It learns, from holdout users only, each user's chance of the outcome with no ad (a **prognostic score**), then compares the two groups on that score.

| Outcome | Head start of the ad group with no ad | 95% interval | Share of the plain effect | Day 1 yardstick | New check |
|---|---|---|---|---|---|
| Visit | 0.28 points | [0.24, 0.32] | 27% | Pass (0.026, limit 0.10) | **Fail** |
| Conversion | 0.013 points | [0.005, 0.020] | 11% | Pass (0.006, limit 0.10) | **Fail** |

- Two checks agree on the size of the bias: this one says 27% for visits, and reweighting removed 26%. They are not independent, since both use the same 12 features. A tilt on something outside those features would be missed by both.
- **A likely cause, offered as a hypothesis:** the dataset pools several separate trials, each with its own mix of users and its own share held out. Pooling trials like that can tilt the combined groups even when each trial was randomized correctly.

---

## Results (v1, Day 3)

Three uplift models were trained on 2,000,961 users and graded on 1,998,555 different users. Every number below comes from the graded set, which no model saw during training.

### 1. The ad's average effect, corrected

Day 3 found that the two experiment groups are not perfectly alike (details in "The correction" below). The headline numbers are now reported two ways. **The reweighted column is the one to quote.**

| Outcome | Plain comparison | Reweighted (primary) | Change |
|---|---|---|---|
| Visit | +1.0483 points [0.9826, 1.1184] | **+0.7726 points [0.7012, 0.8518]** | 26.3% lower |
| Conversion | +0.1177 points [0.1007, 0.1337] | **+0.1048 points [0.0870, 0.1218]** | 11.0% lower |

- Brackets are 95% confidence intervals from 200 bootstrap resamples.
- Both reweighted intervals sit well above zero. The ad works, somewhat less than the plain comparison claimed.
- In plain words: the ad adds about **10.5 conversions per 10,000 users**.

### 2. Which model ranks users best (outcome: visits)

The score is the **Qini coefficient**: how much better a model's ranking is than picking users at random. Zero means no skill.

| Model | Qini, plain | 95% interval | Qini, reweighted |
|---|---|---|---|
| **S-learner** (one model, group is a feature) | **+0.3984** | [0.3713, 0.4326] | **+0.3393** |
| X-learner (two models, then cross-estimates) | +0.3878 | [0.3557, 0.4217] | +0.3251 |
| Response model (benchmark: rank by who is most active, no causal step) | +0.3569 | [0.3281, 0.3892] | +0.2948 |
| T-learner (one model per group) | +0.3562 | [0.3254, 0.3846] | +0.2910 |

Head to head, on the same resamples (an interval that excludes zero means a real difference):

| Comparison | 95% interval of the difference | Reading |
|---|---|---|
| S-learner minus T-learner | [0.0169, 0.0699] | S-learner is better |
| S-learner minus X-learner | [-0.0093, 0.0358] | Too close to call |
| S-learner minus Response model | [0.0204, 0.0652] plain, [0.0239, 0.0681] reweighted | S-learner is better |

- Every model beats random targeting with an interval that excludes zero.
- The order of the models is the same plain and reweighted.
- Users in the S-learner's top 10% show an uplift of 6.40 points (plain), against an average near 1 point.

![Qini curves, visit outcome](../reports/figures/06_qini_visit.png)

### 3. What a marketer can do with it

S-learner ranking, reweighted, visit outcome:

| Show the ad to the top | Ad volume cut | Extra visits kept | If chosen at random |
|---|---|---|---|
| 5% | 95% | 60.4% | 5% |
| 10% | 90% | 77.9% | 10% |
| **20%** | **80%** | **91.8%** | 20% |
| 30% | 70% | 97.0% | 30% |
| 50% | 50% | 100.7% | 50% |

> Show the ad to the top 20% of users ranked by the model, and about 92% of the extra visits the ad produces are kept, with 80% fewer ads shown.

What this sentence assumes:
- Each ad shown costs about the same. If active users cost more to reach, the saving is smaller.
- These shares are point estimates. Confidence intervals for them are a Day 4 item.
- The 50% row reads slightly above 100% because the bottom half contributes about zero, give or take noise.

### 4. Where the uplift models do not win yet

- **On conversions, the response model ranks better than all three uplift learners** (reweighted Qini 0.0459 against 0.0358 for the S-learner, and each difference interval excludes zero).
- Reason: the learners were trained on visits, and conversions are rare (569 in the graded holdout group).
- **Resolved on Day 4:** see "The conversion question, answered by experiment" above. The cause was the model settings, and with good settings the uplift model and the benchmark tie.

### The correction

The Day 1 check said the two groups were alike. That check was too lenient, and this section corrects the record.

| What was measured on the graded set | Value |
|---|---|
| Can a model guess the group from the features? (AUC, 0.50 is pure guessing) | 0.5103 |
| Ad-group share among the 10% of users the model finds most "ad-group-like" | 86.88%, against 85.0% overall |
| Visit rate with no ad, that same 10% of users | 17.0%, against 1% to 5% for everyone else |
| Conversion rate with no ad, that same 10% of users | 0.92% |

- The tilt between groups is small. It matters because it sits on exactly the users who visit and convert the most with no ad at all.
- The ad group holds slightly more of those users, so a plain comparison gives the ad credit for behavior that would have happened anyway.
- **The fix is reweighting** (inverse propensity weighting): estimate each user's chance of being in the ad group, then weight users so both groups represent the same mix. The estimated chance matched the actual share (86.97% against 86.88%), which is the evidence the weights can be trusted.
- **Lesson for the next check:** a small feature gap is only safe if it does not line up with the outcome. A stricter randomization check is a Day 4 item.

Evidence files: `reports/04_train_val_manifest.json`, `reports/05_models/`, `reports/06_model_comparison.json`, `reports/07_reweighted_summary.json`.

### How the scoreboard itself was checked

Before grading any real model, the scoring code was run on made-up data where the true uplift of every user is known (`scripts/06_scoreboard_selftest.py`). Six checks passed, including: a perfect ranking scores above zero, a random ranking scores about zero, a reversed ranking scores below zero, and the curve ends exactly at the average effect.

---

## Day 1 baseline (v0, superseded by the corrected numbers above)

> **Correction note (Day 3):** the figures in this section are the plain comparison on the full build set. They overstate the effect (visits by about 26%, conversions by about 11% on the graded set). They are kept here unchanged as the project's record.

**Baseline: the ad's average effect**, measured on 11,185,443 users from a randomized experiment.

| Outcome | Holdout group | Ad group | Effect (ATE) | 95% confidence interval | Relative lift |
|---|---|---|---|---|---|
| Conversion | 0.1931% | 0.3083% | **+0.1152 points** | [0.1077, 0.1227] | +59.6% |
| Visit | 3.8036% | 4.8473% | **+1.0437 points** | [1.0117, 1.0757] | +27.4% |

**In plain words**
- Out of every 10,000 users, about 19 convert with no ad and about 31 convert with the ad.
- The ad adds roughly **11.5 conversions per 10,000 users**.
- Both intervals sit well above zero, so the effect is real, not luck.

**What this number is:** the effect of being *assigned* to the ad group. Assignment was random, which is what makes the claim causal.

**What came next:** this is the average across everyone. The engine's job is to find *which* users carry most of that effect (see the Day 3 results above).

---

## Checks behind the baseline

### 1. The two groups are alike (randomization check)

| Check | Result | Reading |
|---|---|---|
| Feature by feature: largest standardized mean difference | 0.0497 (on `f3`), limit 0.10 | Balanced |
| All features together: can a model guess the group? (AUC) | 0.5038, where 0.50 is pure guessing | Read as "it cannot" on Day 1. Day 3 showed this small edge matters (see "The correction"). |

- The second-largest feature difference was `f6` at 0.0396. Both are recorded here for transparency.
- This check ran on a 10% sample of the full file, before the split below was made. It read group averages only.
- Full table: `reports/01_randomization_check.csv`

### 2. A sealed test set (frozen 80/20 split)

| Set | Rows | Ad-group share | Visit rate | Conversion rate | Used for |
|---|---|---|---|---|---|
| Build | 11,185,443 | 84.9985% | 4.6907% | 0.2911% | Exploring, training, tuning |
| Replay | 2,794,149 | 85.0062% | 4.7331% | 0.2941% | Sealed until Day 7, then opened once and graded |

- Fixed seed (42), so the same rows land in the same set on every run.
- Every row carries a `row_id` (its position in the original file) for traceability.
- Receipt: `reports/02_split_manifest.json`

### 3. More data, tighter estimate

| Data used | Conversion effect | 95% interval | Interval width |
|---|---|---|---|
| 10% of build (1,118,545 users) | +0.1330 points | [0.1096, 0.1563] | 0.0467 |
| Full build (11,185,443 users) | +0.1152 points | [0.1077, 0.1227] | 0.0150 |

- Ten times the data made the interval about 3.1 times narrower (the square-root rule: the square root of 10 is about 3.16).
- Full numbers: `reports/03_baseline_ate.json`

---

## Cloud foundation (Day 2)

The same question now runs in the cloud, built entirely from code.

```
  D: drive                      AWS portfolio account (us-west-2)
  build_full.parquet  --upload-->  S3 data bucket  curated/build/
                                         |
                                         |  described by
                                         v
                                   Glue Data Catalog   database aie_db, table build (17 columns, schema in code)
                                         |
                                         |  read by
                                         v
                                   Athena workgroup aie-wg   (1 GB scan limit per query, enforced)
                                         |
                                         v
                                   S3 results bucket   (results expire after 7 days)

  Watching the whole account:  AWS Budgets alarm  ($1 early warning, $5 limit, forecast)
```

### Proof the cloud path is correct

The baseline query ([`sql/01_baseline_rates.sql`](../sql/01_baseline_rates.sql)) run in Athena returns exactly the Day 1 numbers computed locally in Python.

| Group | Users | Conversion | Visit | Matches Day 1 |
|---|---|---|---|---|
| Holdout | 1,677,987 | 0.1931% | 3.8036% | Exact |
| Ad group | 9,507,456 | 0.3083% | 4.8473% | Exact |

It returned the same numbers again after the entire cloud side was destroyed and rebuilt from code (`ops/park.ps1`, then `ops/unpark.ps1`).

### What it costs

Design rule: **if nothing is running, nothing is billed.** Every piece is pay-per-use. Nothing bills by the hour.

| Item | Cost | Note |
|---|---|---|
| Idle, resources up | about $0.0038 per month | 170.2 MB of storage. The only idle cost. |
| Idle, parked | $0 | `ops/park.ps1` removes the project's resources. The data is a copy, the original stays local. |
| One baseline query | about $0.00005 | Scanned 1.1 MB of 170.2 MB in about 1 second. Athena bills a 10 MB minimum. |
| Worst case for any single query | about $0.005 | The workgroup cancels queries above 1 GB scanned. |

**Why the query scanned under 1% of the file:** Parquet stores each column separately, and the query needs only 3 of the 17 columns.

### How it is isolated and guarded

- **Separate AWS account.** The project runs in a dedicated portfolio account inside an AWS Organization, apart from any other workload. Terraform refuses to run in any other account (`allowed_account_ids`).
- **No stored keys.** Access is through a borrowed role with short-lived credentials.
- **Every resource tagged** automatically (`Project`, `Environment`, `Owner`, `ManagedBy`, `CostCenter`) through the provider's `default_tags`.
- **Budget alarm created first**, before any other resource. It counts spend before credits, so a credit cannot hide a charge.
- **Account-wide resources have their own Terraform state** (`infra/account-baseline`), so parking the project can never remove the alarm.
- **Buckets:** public access blocked, encrypted at rest, abandoned upload pieces cleaned after 1 day.
- **Account numbers and email addresses are not in this repository.** They live in `terraform.tfvars`, which is git-ignored.

### Operations commands (Windows PowerShell)

| Command | What it does |
|---|---|
| `ops\idle_check.ps1` | Read-only. Counts every resource type that bills while idle (expects 0 of each) and reports storage cost. |
| `ops\park.ps1` | Removes the project's AWS resources, including model versions and the saved pipeline. Refuses to run if the local original of the data is missing or a job is still running. |
| `ops\unpark.ps1` | Rebuilds from Terraform, re-uploads the data, verifies with the baseline query, and saves the pipeline in SageMaker again. |
| `ops\rehearse_local.ps1` | Runs the three pipeline stations on the local machine at full size. No cloud, no cost. |

A plain-language reference for every AWS service, Terraform concept, and causal ML concept used so far is in [`SERVICES-REFERENCE.md`](../SERVICES-REFERENCE.md).

---


---

## Reproduce Day 1

Requires Python 3.14 and about 2 GB of free disk space. Commands are for Windows PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python scripts\01_pull_data.py
python scripts\02_randomization_check.py
python scripts\03_freeze_split.py
python scripts\04_baseline_ate.py
```

| Script | What it does | Writes |
|---|---|---|
| `01_pull_data.py` | Downloads the data (three fallback sources), converts to Parquet, builds a reproducible 10% sample | `data/raw/` |
| `02_randomization_check.py` | Tests whether the two groups are alike | `reports/01_randomization_check.csv` |
| `03_freeze_split.py` | Freezes the 80/20 build and replay split | `data/processed/`, `reports/02_split_manifest.json` |
| `04_baseline_ate.py` | Computes the average ad effect with confidence intervals | `reports/03_baseline_ate.json` |

---

## Reproduce Day 3

Runs after the Day 1 steps. No cloud resources are needed.

```powershell
python scripts\05_make_train_val.py
python scripts\06_scoreboard_selftest.py
python scripts\07_fit_learner.py --learner s --outcome visit
python scripts\07_fit_learner.py --learner t --outcome visit
python scripts\07_fit_learner.py --learner x --outcome visit
python scripts\08_compare_models.py
python scripts\09_reweighted_summary.py
```

| Script | What it does | Writes |
|---|---|---|
| `05_make_train_val.py` | Draws the training and graded sets from the build set (seed 2026, no shared rows) | `data/processed/`, `reports/04_train_val_manifest.json` |
| `uplift_metrics.py` | The scoreboard: Qini curve and coefficient, uplift in the top share, decile table, bootstrap intervals | (imported by other scripts) |
| `06_scoreboard_selftest.py` | Tests the scoreboard on made-up data with known answers | `reports/figures/05_scoreboard_selftest.png` |
| `uplift_learners.py` | S-learner, T-learner, X-learner on gradient-boosted trees | (imported by other scripts) |
| `07_fit_learner.py` | Trains one learner, scores the graded set, saves the model | `models/`, `reports/05_models/` |
| `08_compare_models.py` | Leaderboard, head-to-head intervals, business table, Qini chart | `reports/06_model_comparison.json`, `reports/figures/06_qini_visit.png` |
| `09_reweighted_summary.py` | Estimates each user's chance of being in the ad group and recomputes everything with weights | `reports/07_reweighted_summary.json` |

**Leakage guard:** models see only `f0` to `f11`. The columns `exposure`, `visit`, and `conversion` are never used as features.

---

## Reproduce Day 4

Local rehearsal, no cloud resources:

```powershell
python scripts\10_randomization_check_v2.py
powershell -NoProfile -ExecutionPolicy Bypass -File ops\rehearse_local.ps1
```

On AWS (needs an account, the `portfolio` profile, and Terraform):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops\unpark.ps1
python pipeline\pipeline.py run --sample-fraction 0.05
python pipeline\pipeline.py run --sample-fraction 1.0
powershell -NoProfile -ExecutionPolicy Bypass -File ops\park.ps1
```

| File | What it does |
|---|---|
| `pipeline/process.py` | Station 1. Cuts the build set into a training set and a graded set. `--sample-fraction` shrinks both for cheap test runs. |
| `pipeline/train.py` | Station 2. Fits the uplift learner, the benchmark, and the guess-the-group model. Dials: `--learner`, `--outcome`, `--settings`. |
| `pipeline/evaluate.py` | Station 3. Reweighted Qini with intervals, and the gate's number, written to `evaluation.json`. |
| `pipeline/pipeline.py` | The pipeline definition. `deploy` saves it in SageMaker (free). `run` starts one execution and watches it to the end. |
| `infra/iam.tf`, `infra/sagemaker.tf` | The job role, the registry group, and log groups with a 7 day expiry. |

Each station runs the same way on a laptop and in a SageMaker job, because every folder is an argument.

---

## Reproduce Day 5

Local, no cloud resources:

```powershell
python -m unittest discover -s serving\tests
python serving\run_evals.py --writer template
```

On AWS:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops\unpark.ps1
python pipeline\pipeline.py run --sample-fraction 1.0
powershell -NoProfile -ExecutionPolicy Bypass -File ops\demo_api.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File ops\park.ps1
```

| File | What it does |
|---|---|
| `pipeline/plan.py` | Station 6. Scores the graded users and builds the 100-row targeting table with 95% ranges. |
| `serving/handler.py` | The Lambda function: routes, input rules, the secret check, the arithmetic. |
| `serving/memo.py` | The two memo writers and the fallback to the template. |
| `serving/checks.py` | The three checks every memo must pass. |
| `serving/tests/`, `serving/evals/`, `serving/run_evals.py` | 28 unit tests, 18 evaluation questions, 20 memos that must fail or pass, and the grader. |
| `infra/lambda.tf`, `infra/api.tf` | The function, its role and log group, the HTTP API, its routes and rate limit. |
| `ops/demo_api.ps1` | Calls the live API five ways and saves the evidence. |

---


---

## Roadmap

| Day | Unit of work | Status |
|---|---|---|
| 1 | Measurement first: data, randomization check, frozen split, baseline | Done |
| 2 | Terraform foundation and data lake on AWS, cost guards, park and unpark | Done |
| 3 | Uplift models v1, scoreboard, reweighting correction | Done |
| 4 | Automated SageMaker training pipeline with a gate, stricter randomization check, conversion experiments | Done |
| 5 | "Who to target" API, plain-language memo with code checks, evaluation set | Done |
| 6 | Outside review and fixes: fair benchmark, memo checks, API fails closed, approval and roles | Done |
| 7 | CI on every push (proven by a deliberate break), sealed replay grade, alarms, drift check, two failure drills, runbook | Done |
| 8 | What the edge is worth in visits, README restructured to lead with the result, architecture page, a web page for the targeting table, this build log split out | Done |
