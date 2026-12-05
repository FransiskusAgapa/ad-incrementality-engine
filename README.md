# Ad Incrementality Engine

**The question this project answers:** which users should a business actually spend ad money on?

Most ad targeting pays for people who would have bought anyway. That spend changes nothing. This engine measures the extra conversions an ad truly causes (its **incrementality**), then scores each user so the budget goes where the ad makes a difference.

**Status:** Day 2 of 7 complete (measurement first, then the cloud foundation). Models, pipeline, API, and operations follow.

---

## Results so far (v0, Day 1)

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

**What comes next:** this is the average across everyone. The engine's job (Day 3 onward) is to find *which* users carry most of that effect.

---

## Why the baseline can be trusted

### 1. The two groups are alike (randomization check)

| Check | Result | Reading |
|---|---|---|
| Feature by feature: largest standardized mean difference | 0.0497 (on `f3`), limit 0.10 | Balanced |
| All features together: can a model guess the group? (AUC) | 0.5038, where 0.50 is pure guessing | It cannot |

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

A plain-language reference for every AWS service and Terraform concept used so far is in [`SERVICES-REFERENCE.md`](SERVICES-REFERENCE.md).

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
  requirements.txt           exact package versions
  SERVICES-REFERENCE.md      plain-language notes on each service used
```

---

## Roadmap

| Day | Unit of work | Status |
|---|---|---|
| 1 | Measurement first: data, randomization check, frozen split, baseline | Done |
| 2 | Terraform foundation and data lake on AWS, cost guards, park and unpark | Done |
| 3 | Uplift models, version 1 | Next |
| 4 | Automated training pipeline | |
| 5 | "Who to target" API and plain-language explanation layer | |
| 6 | CI/CD, alarms, replay feeder, incident drill | |
| 7 | Architecture write-up, results, operations notes | |
