# Ad Incrementality Engine

**The question this project answers:** which users should a business actually spend ad money on?

Most ad targeting pays for people who would have bought anyway. That spend changes nothing. This engine measures the extra conversions an ad truly causes (its **incrementality**), then scores each user so the budget goes where the ad makes a difference.

**Status:** Day 3 of 7 complete (measurement, cloud foundation, first uplift models). Pipeline, API, and operations follow.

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

![Qini curves, visit outcome](reports/figures/06_qini_visit.png)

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
- Next step (Day 4): train learners directly on conversions using the 7,185,927 reserve rows, and give each learner the user's own estimated chance of being in the ad group.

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
| Replay | 2,794,149 | 85.0062% | 4.7331% | 0.2941% | Sealed until Day 6, then replayed as live traffic |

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

The baseline query ([`sql/01_baseline_rates.sql`](sql/01_baseline_rates.sql)) run in Athena returns exactly the Day 1 numbers computed locally in Python.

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
| `ops\park.ps1` | Removes the project's AWS resources. Refuses to run if the local original of the data is missing. |
| `ops\unpark.ps1` | Rebuilds from Terraform, re-uploads the data, and verifies with the baseline query. |

A plain-language reference for every AWS service, Terraform concept, and causal ML concept used so far is in [`SERVICES-REFERENCE.md`](SERVICES-REFERENCE.md).

---

## Data

- **Dataset:** Criteo Uplift Prediction Dataset (v2.1), 13,979,592 users.
- **Columns:** 12 anonymized features (`f0` to `f11`), `treatment` (assigned to the ad group), `exposure` (actually saw an ad), `visit`, `conversion`.
- **License:** CC BY-NC-SA 4.0. Non-commercial use.
- **The data is not in this repository.** The first script downloads it.
- **Citation:** Diemert, E., Betlei, A., Renaudin, C., Amini, M.-R. "A Large Scale Benchmark for Uplift Modeling." AdKDD 2018.
- **Source:** https://ailab.criteo.com/criteo-uplift-prediction-dataset/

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

## Repository layout

```
ad-incrementality-engine/
  scripts/                   numbered Python steps, run in order
  sql/                       queries run in Athena
  infra/                     Terraform for this project (buckets, catalog, workgroup)
    account-baseline/        Terraform for the whole account (budget alarm), separate state
  ops/                       idle check, park, unpark
  reports/                   evidence files (tracked in git)
  data/                      downloaded and processed data (not tracked in git)
  models/                    trained model files (not tracked in git, rebuilt by script 07)
  requirements.txt           exact package versions
  SERVICES-REFERENCE.md      plain-language notes on each service used
```

---

## Roadmap

| Day | Unit of work | Status |
|---|---|---|
| 1 | Measurement first: data, randomization check, frozen split, baseline | Done |
| 2 | Terraform foundation and data lake on AWS, cost guards, park and unpark | Done |
| 3 | Uplift models v1, scoreboard, reweighting correction | Done |
| 4 | Automated training pipeline, conversion-specific learners | Next |
| 5 | "Who to target" API and plain-language explanation layer | |
| 6 | CI/CD, alarms, replay feeder, incident drill | |
| 7 | Architecture write-up, results, operations notes | |
