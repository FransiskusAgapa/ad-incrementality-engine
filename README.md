# Ad Incrementality Engine

**The question this project answers:** which users should a business actually spend ad money on?

Most ad targeting pays for people who would have bought anyway. That spend changes nothing. This engine measures the extra conversions an ad truly causes (its **incrementality**), then scores each user so the budget goes where the ad makes a difference.

**Status:** Day 1 of 7 complete (measurement first). Models, pipeline, API, and operations follow.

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
  scripts/            numbered, run in order
  reports/            evidence files (tracked in git)
  data/               downloaded and processed data (not tracked in git)
  requirements.txt    exact package versions
```

---

## Roadmap

| Day | Unit of work | Status |
|---|---|---|
| 1 | Measurement first: data, randomization check, frozen split, baseline | Done |
| 2 | Terraform foundation and data lake on AWS | Next |
| 3 | Uplift models, version 1 | |
| 4 | Automated training pipeline | |
| 5 | "Who to target" API and plain-language explanation layer | |
| 6 | CI/CD, alarms, replay feeder, incident drill | |
| 7 | Architecture write-up, results, operations notes | |
