# Services Reference

A living, plain-language note on every AWS service and Terraform concept this project touches. Each entry says what the thing is, what job it does here, and what it costs when idle.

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
