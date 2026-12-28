# Architecture

How the Ad Incrementality Engine is put together, why each part was chosen, and what happens when a part fails. The short version is in the [README](../README.md). The day-by-day record is in the [build log](BUILD_LOG.md).

---

## 1. The whole system in one picture

```
                         YOUR LAPTOP                                        GITHUB
              data, experiments, local rehearsal                  every push runs three checks:
                            |                                     tests, Terraform, privacy scan
                            | upload (unpark)
                            v
 +------------------------------ AWS, one region, built by Terraform ------------------------------+
 |                                                                                                 |
 |  DATA                TRAINING (SageMaker Pipeline)                        ANSWERING             |
 |                                                                                                 |
 |  S3 data bucket      [1 Prepare] -> [2 Train] -> [3 Grade] -> [4 Gate]    client                |
 |  (versioned)                                                    |  |        |                   |
 |      ^                                                    no <--+  +--> yes v                   |
 |      |                                                   stop         |   API Gateway           |
 |  Glue catalog                                                         v   (rate limit)          |
 |  + Athena                                              [5 Register as Approved]  |              |
 |  (ask the data                                          Model Registry           v              |
 |   questions in SQL)                                                   |       Lambda            |
 |                                                                       v         |               |
 |                                                         [6 Plan] writes the     | reads         |
 |                                                         targeting table  -----> | (every 60 s)  |
 |                                                         to S3 pipeline/serving/                 |
 |                                                                                                 |
 |  WATCHING:  CloudWatch alarms (4) --> SNS topic --> email                                       |
 +-------------------------------------------------------------------------------------------------+
```

Two sides that never run at the same moment:

- **The training side** runs only when a model is retrained. It takes about 10 minutes and costs about $0.04.
- **The answering side** runs on each request. It looks up a saved table. No model runs.

The only thing that connects them is one file in S3: the targeting table.

---

## 2. The parts, one by one

### Data

| Part | What it does | Why this one |
|---|---|---|
| S3 data bucket | Holds the data, the pipeline's files, and the published table | Pay only for what is stored. Versioning keeps every earlier copy of a file, which is what makes a rollback possible. |
| Glue catalog | Describes the data files as a table: column names and types | Lets Athena query files in S3 without loading them into a database |
| Athena | Runs SQL on the files | Billed per query by data scanned, nothing while idle. The workgroup cancels any query above 1 GB scanned. |

### Training: six stations

| Station | What it does | What it hands to the next one |
|---|---|---|
| 1 Prepare | Cuts the data into a training set and a graded set, with no shared users | Two files |
| 2 Train | Fits four models: the uplift learner, two benchmarks, and the reweighting model | One model file |
| 3 Grade | Scores all of them on the graded set, with a 95% range for each lead | `evaluation.json`, which holds the gate number |
| 4 Gate | Reads one number: the low end of the learner's lead over the harder benchmark. Above zero is yes. | Yes or no |
| 5 Register | Records the model in the Model Registry as Approved | A model version |
| 6 Plan | Builds the 100-row targeting table and publishes it | The file the API reads |

- **Why SageMaker Pipelines:** each station is a job that starts, runs, and ends. Nothing stays switched on between runs. The pipeline also records which run produced which model.
- **Why the stations are plain Python scripts with folders as arguments:** the same six scripts run on a laptop with no AWS account. Every cloud run was rehearsed locally first, at no cost.
- **Why station 6 waits for station 5:** if recording the model fails, no table goes out. A table is never served for a model that is not on the record.

### Answering

| Part | What it does | Why this one |
|---|---|---|
| API Gateway (HTTP API) | The front door. Limits requests to 2 per second, burst 5. | Billed per request. The rate limit caps how much a flood of requests can cost. |
| Lambda | Checks the secret, looks up the row, does the arithmetic, writes and checks the memo | Billed per request. Nothing by the hour. |
| The table in memory | The function keeps a copy and rereads S3 every 60 seconds | Fast answers and fewer reads. The price: a bad table and a fix both take up to a minute to arrive. |

How a memo is made:

1. **Code writes every sentence that holds a number,** straight from the table.
2. A short note in plain words is added. By default it comes from a template. A language model can write it instead, and it is given no numbers.
3. **A checker reads the finished memo:** the number sentences are untouched, no other numbers appear, a range is shown, and nothing is promised.
4. If the check fails, the template memo is sent instead and the rejected note is logged.

### Watching

| Alarm | Rings when | What a caller experiences |
|---|---|---|
| Server errors | The API returns errors | Errors |
| Out of capacity | Requests are being turned away by Lambda | Some requests refused |
| Memo fallbacks | The written note is rejected 3 or more times in 5 minutes | Nothing. The plain memo is sent. |
| Feature drift | New users look different from the users the model learned from | Nothing yet. It is a warning. |

All four send an email through one SNS topic. Written steps for each are in the [runbook](../RUNBOOK.md).

---

## 3. Who is allowed to do what

Three roles, each with the smallest set of permissions that lets it work.

| Role | Used by | Can | Cannot |
|---|---|---|---|
| Job role | Stations 1 to 5 | Read the data, write the pipeline's working files, register a model | Write to the folder the API reads. An explicit Deny blocks it, and a Deny beats any Allow. |
| Publisher role | Station 6 only | What a job needs to run, plus write the targeting table to the folder the API reads | Nothing is denied beyond that. Its protection is that only station 6 is given it. |
| API role | The Lambda function | Read the targeting table, write its own logs | Write to S3 at all |

- **Why two roles on the training side:** only a job that runs after the gate and after Register can publish. A training job that goes wrong cannot overwrite what callers see.
- **A known gap:** the pipeline itself and stations 1 to 5 share the job role, and that role is able to hand the publisher role to a job. Giving the pipeline its own role closes it.
- **The API secret** is generated by Terraform, never printed, and never committed. If it is missing, the API refuses every request.

---

## 4. What happens when something breaks

| Failure | What happens | Who or what fixes it |
|---|---|---|
| A new model is worse than a benchmark | The gate says no. Nothing is recorded or published. | Nothing to fix. Callers keep the last approved table. |
| A pipeline job crashes | The run stops. Nothing is published. | Rerun after reading the job's log |
| The published table is broken | Within 60 seconds the API returns errors, never a wrong number. The alarm rings about 2 minutes after the break. | A person restores the previous version from S3 version history. The API is healthy within a minute. |
| The secret is missing | Every request is refused | Rebuild with Terraform |
| A flood of requests | The rate limit refuses the extra ones | Nothing to fix |
| The written note makes a promise or adds a number | The checker rejects it and the template memo is sent | Nothing to fix. Three in five minutes rings an alarm. |

Measured in a drill where the table was broken on purpose: detected in about 2 minutes, healthy 14 seconds after the rollback.

**The honest gaps:**
- Recovery needs a person. Until they act, callers get errors. The next lever is to keep serving the last good table when a reread fails, and to alarm on the failed reread.
- A table with the right shape and wrong numbers would ring no alarm. Only the gate guards against it.

---

## 5. Terraform, file by file

Everything in AWS is created from the files in `infra/`. 37 resources when built, 0 when parked.

| File | What it creates | Why it is its own file |
|---|---|---|
| `providers.tf` | Nothing. It names the AWS provider and its version. | Version pins live in one place |
| `variables.tf` | Nothing. The dials: region, names, alarm thresholds, the alert email. | Every value that can change is listed once |
| `locals.tf` | Nothing. Names built from the variables. | Keeps naming consistent across files |
| `s3.tf` | Two buckets, with encryption, public access blocked, versioning, and expiry rules | Everything about storage is read together |
| `glue.tf` | The catalog database and table | The data's description |
| `athena.tf` | The query workgroup with its 1 GB scan cap | The cost guard for queries |
| `iam.tf` | The job role and the publisher role, with their permissions | Who can do what is reviewed in one file |
| `sagemaker.tf` | The Model Registry group and two log groups with a 7 day expiry | The training side's fixed parts |
| `lambda.tf` | The function, its role, its log group, and the generated secret | The answering side's code and identity |
| `api.tf` | The HTTP API, its two routes, the rate limit, and permission to call the function | The front door |
| `alarms.tf` | The email topic, one metric filter, and four alarms | Everything that watches |
| `outputs.tf` | Nothing. It prints the values other tools need, such as the API address. | One place to read results from |

`infra/account-baseline/` is separate, with its own state: a budget alarm for the whole account, which stays in place while this project is parked.

---

## 6. The decisions, and what would change them

| Decision | Chosen over | Why | What would change it |
|---|---|---|---|
| Serve a saved table | A live model endpoint | $0 while idle, answers in under 200 ms, and only a gated model can publish | A need to score one new user on the spot |
| Gate on the low end of the lead | Gate on the size of the lead | A big lead with a range that crosses zero can be luck | Nothing. A stricter bar is one pipeline setting. |
| Two fair benchmarks, and the harder one decides | One benchmark trained on less data | The learner cannot win just by having seen more users | Nothing |
| Code writes the numbers | A language model writes the whole memo | A fluent wrong number is the worst failure here | Nothing. The model's part can grow, the numbers stay in code. |
| Refuse everyone when the secret is missing | Let requests through | A misconfiguration should be loud | Nothing |
| One shared secret | A key per customer | One operator, one demo | A second customer |
| Local Terraform state | Remote state with locking | One operator | A second person, or CI that applies changes |
| Park and unpark | Leave it running | Idle cost of exactly $0 | Regular traffic, where a 10 minute rebuild is not acceptable |
| One sealed set, opened once | Reusing the graded set for the final claim | A set that guided decisions flatters the model | Nothing |
| A person runs the rollback | Automatic rollback | Simple, and proven in a drill | Any use outside working hours. Serving the last good table is the next step. |
