# Services Reference

A living, plain-language note on every AWS service, Terraform concept, and causal ML concept this project touches. Service entries say what the thing is, what job it does here, and what it costs when idle.

New entries are appended as the build continues.

---

## AWS services

### AWS Organizations
- **What it is:** a free feature where one "management" account owns other AWS accounts. Each member account is fully separate, and all bills arrive together.
- **Its job here:** it holds the dedicated portfolio account, walled off from other workloads.
- **Idle cost:** $0. Accounts themselves are free.

### IAM roles and STS
- **IAM role:** a set of permissions that a trusted identity can temporarily put on, like a visitor badge. IAM defines the badge and who may wear it.
- **STS (Security Token Service):** the service that issues the short-lived credentials when a role is borrowed.
- **Their job here:** the `portfolio` login on the laptop borrows `OrganizationAccountAccessRole` in the portfolio account. No long-lived keys are stored for that account.
- **Idle cost:** $0.

### AWS Budgets
- **What it is:** a watcher that compares spending to a limit and sends email.
- **Its job here:** one monthly budget on the whole portfolio account, with alerts at $1 actual, $5 actual, and $5 forecast. It counts spend before credits.
- **Idle cost:** $0 for alert-only budgets.

### Amazon S3
- **What it is:** file storage. A bucket is a named container for files.
- **Its job here:** one bucket holds the dataset. A second bucket receives Athena's result files.
- **Idle cost:** storage only, about $0.023 per GB per month. This project stores 170.2 MB, about $0.004 per month.
- **Guards used:** public access block, encryption at rest with S3's own keys, and lifecycle rules that delete abandoned upload pieces after 1 day and old query results after 7 days.

### AWS Glue Data Catalog
- **What it is:** a store of metadata, meaning descriptions of data: which tables exist, where their files are, what the columns are.
- **Its job here:** database `aie_db` and table `build`, pointing at the `curated/build/` folder. The 17 columns are declared in code (schema first).
- **Idle cost:** $0 at this size. The first million objects and requests each month are free.

### Amazon Athena
- **What it is:** a query engine. You send SQL, it reads files in S3, and you pay per amount of data scanned. No server exists.
- **Its job here:** runs the baseline query inside workgroup `aie-wg`, which enforces a 1 GB scan limit per query.
- **Idle cost:** $0.
- **Run cost:** $5 per terabyte scanned, with a 10 MB minimum per query. The baseline query costs about $0.00005.

### Amazon SageMaker AI: Processing job
- **What it is:** SageMaker rents one machine, opens a container on it, runs one script, saves what the script wrote to S3, and gives the machine back.
- **Job here:** all three pipeline stations (prepare, train, grade) run as Processing jobs.
- **Idle cost:** none. Billed only for the minutes a job runs.

### Amazon SageMaker AI: Pipelines
- **What it is:** an ordered list of steps, and a record of every run with its inputs and results.
- **Job here:** the conductor. It starts each job, passes each station's output to the next, and holds the gate.
- **Idle cost:** none. The saved definition is free. Only the jobs it starts are billed.

### Amazon SageMaker AI: Condition step, property file, `JsonGet`
- **Condition step:** a yes or no test inside the pipeline. It runs no machine.
- **Property file:** a result file the pipeline is allowed to open (`evaluation.json`).
- **`JsonGet`:** points at one number inside that file (`gate.margin_ci_low`).
- **Job here:** together they are the gate.

### Amazon SageMaker AI: Model Registry
- **What it is:** a catalog of model versions. A **model package group** is the shelf, and each **model package** is one numbered version with its metrics and an approval status.
- **Job here:** a version is added only when a run clears the gate, with status `PendingManualApproval`.
- **Good to know:** the registry stores the pointer and the facts. The model file itself stays in S3.
- **Idle cost:** none.

### Execution role, trust policy, permission policy, `iam:PassRole`
- **Execution role:** the IAM role a job wears while it runs. A job is a separate worker and needs its own permissions.
- **Trust policy:** WHO may wear the role. Here: the SageMaker service.
- **Permission policy:** WHAT the wearer may do. Here: only what this project needs.
- **`iam:PassRole`:** permission to hand a role to a service. Limited here to this one role and to SageMaker.

### Amazon CloudWatch Logs
- **What it is:** the service that stores the text a job prints.
- **Job here:** two log groups are created by Terraform before any job runs, with a 7 day expiry. If SageMaker created them itself, logs would be kept, and billed as storage, with no end date.

### Service Quotas
- **What it is:** the per-account limits on how many of each resource may run.
- **Met here:** a new account starts at 0 machines for SageMaker Training jobs, and AWS may decline an increase until the account has history. The pipeline was built to run its train station as a Processing job, where machines were available.

### AWS Lambda
- **What it is:** a service that runs one function when something calls it, and bills for the time it runs.
- **Job here:** the function `aie-api` reads the targeting table, does the arithmetic, writes the memo, and checks it.
- **Good to know:** the function's role may read one file and write its own logs. Nothing else.
- **Idle cost:** none.

### Amazon API Gateway: HTTP API
- **What it is:** the front door that gives a function a web address and passes requests to it.
- **Job here:** two routes, `GET /health` and `POST /plan`, both handed to the Lambda function.
- **Throttling:** a rate limit (2 requests per second, burst of 5). Requests over the limit are refused with `429` before they reach Lambda, which caps cost.
- **Idle cost:** none.

### Amazon Bedrock: `Converse`, guardrails
- **What it is:** a service that offers language models through one API. `Converse` is the operation that sends a message and returns the model's reply. A **guardrail** is a filter placed around the model's input and output.
- **Job here:** the optional second memo writer. It receives finished numbers and writes sentences around them.
- **Met here:** a new account can start with a token limit of 0 for a model, so the call is refused. The template writer is the default, and the code checks run on every memo from either writer.

---

## Terraform concepts

### Provider
- The plugin that knows how to talk to one platform. `hashicorp/aws` talks to AWS. `terraform init` downloads it.

### `default_tags`
- Tags written once in the provider block and stamped on every resource automatically.

### `allowed_account_ids`
- A safety wall in the provider block. Terraform refuses to do anything unless the login lands in the listed account.

### Variables and `terraform.tfvars`
- `variables.tf` declares the inputs. `terraform.tfvars` holds the private values and is git-ignored.

### Locals
- Values computed once and reused, such as bucket names, so a name is never typed twice.

### Data source
- Reads something that already exists and creates nothing. `aws_caller_identity` reads the current account.

### Outputs
- Values printed after `apply` that other commands can read with `terraform output`.

### `plan` and `apply`
- `terraform plan` shows what would change and changes nothing. `-out=tfplan` saves that exact plan. `terraform apply "tfplan"` carries out precisely what was reviewed.

### State
- Terraform's record of what it created (`terraform.tfstate`). It is git-ignored and currently stored locally.
- Each folder has its own state. `infra/` and `infra/account-baseline/` are separate, so destroying one cannot touch the other.

### `.terraform.lock.hcl`
- A receipt of the exact provider version that was downloaded. It is committed so a rebuild uses the same version.

### `dynamic` block
- Writes one nested block per entry in a list. Used to generate the 17 `columns` blocks of the catalog table.

### `force_destroy`
- Lets Terraform delete a bucket or workgroup that still has contents. Used here only because the data in S3 is a copy and the original stays on the local drive.

### `aws_iam_policy_document` (a data source that builds policy text)
- **What it is:** readable blocks that Terraform turns into the JSON text of an IAM policy. It creates nothing in AWS by itself.
- **Used here:** one for the trust policy, one for the permission policy, each statement named for what it allows.

### Inline role policy
- **What it is:** a policy that lives inside one role and is deleted with it.
- **Used here:** the job role's permissions, so removing the role leaves nothing behind.

### `archive_file` (a data source that makes a zip)
- **What it is:** Terraform zips local files during `plan`.
- **Job here:** packs the three serving files into the zip that Lambda runs. When a file changes, the zip's fingerprint changes, and Terraform updates the function.

### `random_password`
- **What it is:** Terraform generates a random value and keeps it in its state.
- **Job here:** the API's shared secret. It is marked sensitive, so it is never printed, and state files are never committed.

---

## Causal ML concepts (Day 3)

### Uplift
- **What it is:** the change in one user's chance of acting that the ad causes. Chance with the ad, minus chance without it.
- **Why it cannot be seen directly:** each user is either shown the ad or not, never both. Uplift is always estimated from groups.

### ATE and CATE
- **ATE (average treatment effect):** the ad's effect averaged over everyone. One number.
- **CATE (conditional average treatment effect):** the effect for users who share certain features. This is what an uplift model predicts.

### The four user types
- **Persuadable:** acts only if shown the ad. The only group where ad money changes anything.
- **Sure thing:** acts either way. **Lost cause:** does not act either way. **Sleeping dog:** acts only if NOT shown the ad.
- **Job here:** the engine tries to rank persuadables at the top.

### S-learner
- **What it is:** one model. The group (ad or holdout) is fed in as one more feature. Uplift is its prediction with the group set to "ad" minus its prediction with the group set to "holdout".
- **Result here:** best on visits.

### T-learner
- **What it is:** two models, one trained on each group. Uplift is the difference of their two predictions.
- **Result here:** weakest on visits. The holdout model learns from only 15% of the data, so its errors are larger, and subtracting two predictions adds their errors together.

### X-learner
- **What it is:** starts like the T-learner, then uses each group's model to estimate what the other group's users would have done, trains two more models on those estimated effects, and blends them.
- **Result here:** statistically tied with the S-learner on visits.

### Response model (the benchmark)
- **What it is:** ranks users by how likely they are to act with no ad. It has no causal step.
- **Its job here:** the bar an uplift model must clear. If "target the most active users" ranks just as well, the causal machinery has not earned its place.

### Qini curve and Qini coefficient
- **Qini curve:** sort users by model score, best first. Walk down the list and plot the extra outcomes the ad produced so far. A good model's curve rises fast, then flattens.
- **Qini coefficient:** the area between that curve and the straight line of random targeting. Zero means no skill. Negative means worse than random.
- **Here:** gains are in percentage points per ad-group user, so every curve ends at the ATE.

### Uplift in the top share
- **What it is:** the measured ad effect among only the users a model ranks highest (for example the top 10%).

### Bootstrap confidence interval
- **What it is:** resample the users many times (200 here), recompute the score each time, and take the middle 95% of the results.
- **Paired differences:** to compare two models, both are scored on the same resamples and the difference is taken each time. An interval of differences that excludes zero means one model is really better.

### Propensity
- **What it is:** a user's chance of being in the ad group, given their features. In a perfect coin-flip experiment it is the same for everyone (0.85 here).
- **Here:** it is close to flat but not exactly, and it runs higher for the most active users.

### Reweighting (inverse propensity weighting)
- **What it is:** give each user a weight based on their propensity, so that the ad group and the holdout group represent the same mix of users.
- **Its job here:** removes the extra credit the ad group received for holding more of the most active users. It lowered the visit effect by 26% and the conversion effect by 11%.

### Leakage
- **What it is:** a feature that carries information from after the decision, or the answer itself.
- **Guard here:** models use `f0` to `f11` only. `exposure`, `visit`, and `conversion` are never features.

### Standardized mean difference and the guess-the-group test
- **Standardized mean difference:** how far apart two groups are on one feature, in units of that feature's spread.
- **Guess-the-group test:** train a model to tell the groups apart. An AUC of 0.50 means it cannot, which is the goal.
- **What Day 3 added:** a small gap is only safe if it does not line up with the outcome.


---

## Pipeline and model concepts (Day 4)

### Pipeline
- **What it is:** the same steps, in the same order, every time, with a record of what went in and what came out.
- **Five roles here:** prepare, train, grade, decide, record.

### Gate
- **What it is:** a written rule that decides whether a result may move forward.
- **Here:** register the model only if the low end of the 95% interval of (learner minus benchmark) is at least the pass mark.
- **Why it is trusted:** it has been seen refusing a model and accepting one.

### Prognostic score
- **What it is:** one number per user: the predicted chance of the outcome with no ad, learned from holdout users only.
- **Job here:** the stricter randomization check compares the two groups on this score. A gap means the ad group had a head start, and the plain comparison gives the ad credit for it.

### Early stopping and patience
- **What it is:** the model adds small trees one at a time and tests itself on held-back users after each. **Patience** is how many trees in a row may fail to help before it stops.
- **Met here:** with settings chosen for a common outcome, every model predicting conversions stopped at exactly its patience (10 trees), which means no tree ever helped.

### Settings for a rare outcome
- **The problem:** a tree's final group of users (a leaf) of 200 holds less than one conversion on average, so each tree fits single lucky users.
- **The settings:** larger leaves (5,000 users), simpler trees, smaller learning steps, more trees allowed, more patience.
- **Result here:** the same models built 348 to 600 trees and ranked users about 40 to 57% better.

### Portable stations
- **What it is:** each station is a plain script that reads folders and writes folders, and every folder is an argument.
- **Why it mattered:** the same script runs on a laptop for free and in a SageMaker job, and the train station could move from a Training job to a Processing job without changing the script's logic.

---

## Serving and evaluation concepts (Day 5)

### Batch serving
- **What it is:** answers are worked out ahead of time and saved, and the API looks them up.
- **Here:** the pipeline saves a 100-row targeting table, and the API reads it. No model machine stays on.
- **Trade-off:** it cannot score one brand-new user on the spot.

### Targeting table
- **What it is:** one row per budget share (1% to 100%): the share of the ad's effect kept, a 95% range, and how that compares with random targeting.
- **Why a range:** the table comes from a sample of users, so each number has uncertainty, and a plan should show it.

### Grounding and the number check
- **Grounding:** an answer is grounded when every claim in it can be traced to a source.
- **Here:** code pulls every number out of the memo and confirms it appears in the facts taken from the table. A memo with an unsupported number is not sent.

### Evaluation set
- **What it is:** a fixed list of questions with rules for what a good answer must contain, graded by code, run the same way every time.
- **Here:** 18 questions, including traps. Any memo writer, template or language model, must pass the same list.

### Fallback
- **What it is:** a safe second path used when the first one fails.
- **Here:** if the language model call fails, or its memo fails a check, the template memo is sent.

### Status codes used
- `200` answered, `400` bad input, `401` missing or wrong secret, `404` unknown route, `429` over the rate limit, `503` no table published yet.
