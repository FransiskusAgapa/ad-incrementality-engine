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
