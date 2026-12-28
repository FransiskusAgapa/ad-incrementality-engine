# Ad Incrementality Engine

**The question:** a business can afford ads for only part of its audience. Which users should get them?

Most ad targeting pays for people who would have visited anyway. That spend changes nothing. This project measures the visits an ad actually **causes**, ranks users by how much the ad changes them, and serves the answer through an API that costs $0 while idle.

**Status:** v1.0, complete. Built in 8 daily units of work. The full record is in the [build log](docs/BUILD_LOG.md).

**Try it:** https://fransiskusagapa.github.io/ad-incrementality-engine/ (pick a budget, see the plan, its range, and the memo). The page reads a saved copy of the table the API serves and makes no request to AWS.

---

## The result

**5% of the ads capture about 60% of the extra visits.** Per 1,000,000 users, showing the ad to everyone causes about 7,726 extra visits. Showing it only to the model's top 5% causes about 4,670.

**The smart list beats the simple one, and the lead is largest when the budget is tight.** "Simple" means targeting the most active users, trained on the same data with the same settings. Both lists show the same number of ads:

| Budget (share of users shown the ad) | More visits from the smart list, per 1,000,000 users | 95% range | Verdict |
|---|---|---|---|
| 5% | +1,569 (about 50% more) | +1,154 to +2,024 | Smart list ahead |
| 10% | +951 (about 19% more) | +520 to +1,398 | Smart list ahead |
| 20% | +467 (about 7% more) | +130 to +818 | Smart list ahead |
| 30% | +362 (about 5% more) | +56 to +683 | Smart list ahead |
| 50% | +218 | -55 to +517 | Too close to call |

**It held on users nothing had touched.** One user in five (2,794,149 users) was sealed on Day 1 and opened once, on Day 7. The model's ranking score there is 0.324 against 0.299 for the fair benchmark: a margin of +0.025, with a 95% range of +0.009 to +0.045. The range excludes zero.

**Where it does not win:** on conversions, a much rarer outcome, the uplift model only ties the simple approach. Five experiments in the build log show why, and the simpler model is the recommended choice there.

How to read these numbers:
- The visits table comes from the graded set (1,998,555 users), which was reused for earlier decisions and leans optimistic. On the sealed set the margin was about a quarter smaller.
- A range that crosses zero means "not proven", so the 50% row is reported as too close to call.
- One dataset, one past experiment. Future users are assumed to behave like these users.

---

## How it works

```
 TRAINING SIDE  (runs when a model is retrained, about 10 minutes, about $0.04)

  [1 PREPARE] -> [2 TRAIN] -> [3 GRADE] -> [4 GATE] --yes--> [5 RECORD as approved] -> [6 PUBLISH the table]
   cut the data   4 models     score on     low end of            Model Registry          100 rows, one per
   into training  (learner,    users the    the margin                                    budget share, to S3
   and graded     2 fair       model never  above zero,     --no--> stop. Nothing is
   sets           benchmarks,  saw          against BOTH            recorded or published.
                  reweighting)              benchmarks

 ANSWERING SIDE  (runs on each request, under 200 ms)

  client --> API Gateway --> Lambda --> reads the published table (kept in memory, reread every 60 s)
             rate limit      1. checks the secret, and refuses everyone if the secret is missing
                             2. looks up the row for the budget
                             3. does the arithmetic in code
                             4. writes the memo, then checks it against the table
```

- **No model runs when a request arrives.** The answer for every budget is worked out once, after training, and saved as a table. The API looks it up.
- **A new model reaches a marketer only by passing the gate.** The gate reads the low end of the model's lead over the harder of two benchmarks. A failed run publishes nothing, so callers keep the last approved table.
- **Everything is Terraform.** One command removes every AWS resource, one command rebuilds it.

The full picture, every part with its reason, who is allowed to do what, what happens when a part fails, and the Terraform files one by one are in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

Services: S3, Glue, Athena, SageMaker Pipelines and Model Registry, Lambda, API Gateway, CloudWatch, SNS, IAM, Bedrock. Plain-language notes on each are in [`SERVICES-REFERENCE.md`](SERVICES-REFERENCE.md).

---

## Design choices and what each one costs

| Choice | Instead of | Why | The price |
|---|---|---|---|
| Serve a saved table | A live model endpoint | $0 while idle, answers in under 200 ms | Cannot score one brand-new user on the spot |
| Gate on the low end of the lead, against the harder benchmark | Gate on the size of the lead | A big lead with a range that crosses zero can be luck | A good model can be refused when data is thin |
| Benchmarks get the same data and settings as the model | A benchmark trained on less data | The model cannot win just by having seen more users | The headline margin is about a quarter smaller |
| Code writes every sentence that holds a number | A language model writes the whole memo | A fluent wrong number is the worst failure for this product | The memo reads plainer |
| The API refuses everyone when its secret is missing | Letting requests through | A misconfiguration should be loud, not open | An outage instead of a quiet exposure |
| One sealed test set, opened once | Reusing the graded set for the final claim | A set that guided decisions flatters the model | One look only, and no tuning after it |
| Park and unpark | Leaving resources up | Idle cost is exactly $0 | About 10 minutes to rebuild before a demo |

---

## Evidence that it works, and that the checks work

Every checker in this project was first shown failing something that should fail.

| Claim | Evidence |
|---|---|
| The scoreboard grades correctly | Tested on made-up data with known answers: a perfect ranking scores above zero, a random one about zero, a reversed one below |
| The visits counter is right | Tested against arithmetic done by hand, and shows an edge of exactly 0 between two identical lists |
| The gate says no | At 5% of the data the range was too wide, and the model was refused |
| The memo checker catches bad memos | 15 memos written to fail are rejected, 5 good ones pass. With a language model writing the note, 17 of 18 passed and the one that failed was caught and replaced |
| Every push is tested | Three jobs on GitHub Actions. A deliberately broken safety check was caught in 45 seconds |
| Failures are detected and recoverable | A broken table was published on purpose: the alarm rang in about 2 minutes, and the API was healthy 14 seconds after the rollback. Callers saw errors, never a wrong number |
| The web page agrees with the API | Both are run on 600 budget and audience combinations on every push, and every number and sentence must match |
| Drift is noticed | 0.00003 on a clean batch, 3.78 on a batch with one feature moved on purpose |
| Idle cost is $0 | `ops/idle_check.ps1` counts 12 resource types that bill by the hour and expects 0 of each |

An outside review on Day 6 found real gaps (an unfair benchmark, a memo checker that passed wrong memos, an API that opened when misconfigured). The findings and fixes are in the build log.

---

## What it costs

| Item | Cost |
|---|---|
| Idle, parked | $0 |
| One full training run on SageMaker | about $0.04 |
| API requests | Billed per request by Lambda and API Gateway. Nothing by the hour |
| Four alarms and one email topic, while unparked | Under $1 per month |

---

## Known limits, and the next lever for each

| Limit | Next lever |
|---|---|
| The lead is small, shrinks as the budget grows, and is not proven at 50% | Recommend the simple list at large budgets |
| On conversions the uplift model only ties | Use the simpler model there, as the build log recommends |
| A broken table means errors until a person runs the rollback | Serve the last good table when a reread fails, and alarm on the failed reread |
| A table with the right shape and wrong numbers would ring no alarm | Only the gate guards against it today. Add a sanity check on publish |
| The SageMaker-trained model was not graded on the sealed set | It is a separate file from the laptop model that was. The sealed set stays closed |
| Terraform state is a local file, and the API uses one shared secret | Remote state with locking, and one key per customer |
| The language model writer is not in the deployed API | The account's quota request was declined. The template writer is the default |

---

## Run it

Requires Python 3.14 and about 2 GB of disk. Commands are for Windows PowerShell. The data is downloaded by the first script and is not in this repository.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python scripts\01_pull_data.py
python scripts\03_freeze_split.py
powershell -NoProfile -ExecutionPolicy Bypass -File ops\rehearse_local.ps1 -SkipBig
python scripts\13_edge_in_visits.py --model-dir data\pipeline_local\visit_2m\model
python -m unittest discover -s tests
python -m unittest discover -s serving\tests
```

Everything above runs on a laptop with no AWS account. The cloud path (`ops\unpark.ps1`, `pipeline\pipeline.py run`, `ops\park.ps1`) and every script's inputs and outputs are in the [build log](docs/BUILD_LOG.md).

---

## Where things are

```
ad-incrementality-engine/
  scripts/                   numbered Python steps, the scoreboard, the learners, the visits counter
  pipeline/                  the six pipeline stations and the SageMaker pipeline definition
  serving/                   the API's code, its memo checks, tests, and evaluation set
  infra/                     Terraform: storage, catalog, roles, registry, API, alarms
  ops/                       idle check, park, unpark, local rehearsal, API demo, failure drill, privacy scan
  tests/                     tests of the scoreboard, the drift score, the visits counter, and the web page
  .github/workflows/         the checks GitHub runs on every push
  reports/                   evidence files behind every number here
  docs/index.html, plan.js   the web page, and its arithmetic (a tested twin of the API's)
  docs/ARCHITECTURE.md       every part, why it was chosen, and what happens when it fails
  docs/BUILD_LOG.md          the full day-by-day record
  RUNBOOK.md                 written steps for each alarm
  SERVICES-REFERENCE.md      plain-language notes on each service and concept
```

---

## Data

- **Dataset:** Criteo Uplift Prediction Dataset (v2.1), 13,979,592 users, from a real randomized ad experiment.
- **License:** CC BY-NC-SA 4.0. Non-commercial use. The code in this repository is MIT.
- **Citation:** Diemert, E., Betlei, A., Renaudin, C., Amini, M.-R. "A Large Scale Benchmark for Uplift Modeling." AdKDD 2018.
- **Source:** https://huggingface.co/datasets/criteo/criteo-uplift

## How this project was built

It was built with an AI coding assistant. The measurements, the decisions, the wrong turns, and the corrections are written down in the build log so each one can be checked.
