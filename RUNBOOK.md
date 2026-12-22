# Runbook

Written steps for each alarm this project can raise. Each entry answers four questions in order:
what does the alarm mean, how bad is it, what do I do first, and how do I confirm it is over.

**The rule for every entry: stop the harm first, find the cause second.**

All commands run from the project root. They assume the project is unparked.

| Alarm | What a caller experiences | First move |
|---|---|---|
| `aie-api-server-errors` | Errors instead of answers | Roll back the targeting table |
| `aie-api-out-of-capacity` | Some requests refused | Check for a traffic burst, then raise the limit |
| `aie-api-memo-fallbacks` | Nothing. They get the plain memo. | Switch the memo writer to `template` |
| `aie-feature-drift` | Nothing yet | Check the model against fresh results before changing anything |

---

## The API returns errors

**Alarm:** `aie-api-server-errors`. The API returned at least one server error (a status from 500 to 599) in a minute.

**What it means:** callers are getting failures. They are not getting wrong numbers: when the API cannot read a valid table it refuses to answer.

**Likely causes, most common first:**
1. The targeting table is broken or was replaced by a bad file. Status `500`.
2. No table has been published since the last rebuild. Status `503`.
3. A code change broke the function.

**Step 1. Confirm.**

```powershell
Invoke-WebRequest "$(terraform -chdir=infra output -raw api_url)/health" -UseBasicParsing | Select-Object StatusCode, Content
```

A `200` means it has already recovered. Anything else, continue.

**Step 2. Stop the harm: put the previous table back.** The bucket keeps every past copy of the table.

```powershell
$bucket = terraform -chdir=infra output -raw data_bucket
$key = "pipeline/serving/targeting_table.json"
aws s3api list-object-versions --bucket $bucket --prefix $key --profile portfolio --query "Versions[].[VersionId,LastModified,IsLatest,Size]" --output table
```

Pick the newest version that is **not** the latest, and whose size looks like a real table (tens of kilobytes, not a few bytes). Then restore it:

```powershell
aws s3api copy-object --bucket $bucket --key $key --copy-source "$bucket/${key}?versionId=PASTE_THE_VERSION_ID" --profile portfolio
```

**Step 3. Confirm it is over.** The API rereads the table once a minute, so allow up to 60 seconds, then repeat Step 1. Expect `200`. The alarm clears about two minutes after the last error.

**Step 4. Find the cause.** Now that callers are safe:

```powershell
aws logs tail /aws/lambda/aie-api --since 30m --profile portfolio --region us-west-2
```

Look for lines starting with `ERROR`. Do not publish a new table until the cause is known.

**If the status was `503`:** there is no table to roll back to. Run the pipeline. A table is published only when a model passes the gate.

**Measured in a drill (2026-12-22):** errors began 52 seconds after a broken table was published, the alarm rang at 119 seconds, and the API was healthy 14 seconds after the rollback.

---

## The API is out of capacity

**Alarm:** `aie-api-out-of-capacity`. Lambda refused to start the function because too many copies were already running.

**What it means:** real callers are being turned away. This is different from the rate limit, which refuses on purpose at the front door with a `429`.

**Step 1. See how much traffic arrived.**

```powershell
aws cloudwatch get-metric-statistics --namespace AWS/Lambda --metric-name Invocations --dimensions Name=FunctionName,Value=aie-api --start-time (Get-Date).AddMinutes(-30).ToUniversalTime().ToString("s") --end-time (Get-Date).ToUniversalTime().ToString("s") --period 60 --statistics Sum --profile portfolio --region us-west-2 --query "sort_by(Datapoints,&Timestamp)[].[Timestamp,Sum]" --output table
```

**Step 2. Decide.**
- A short burst from one caller: the rate limit should have absorbed it. Lower `api_burst_limit` in `infra/variables.tf`.
- Steady real demand: this account allows 10 copies of the function at once. Ask AWS to raise the concurrency limit, and tell callers to retry after a short wait.

**Step 3. Confirm it is over.** The alarm clears after a full minute with no refusals.

---

## The model's notes keep failing

**Alarm:** `aie-api-memo-fallbacks`. The model's opening note was rejected three or more times in five minutes.

**What it means:** readers are fine. Each one received the plain memo built by code. The model writer needs attention.

**Step 1. Stop the noise: switch to the plain writer.** Set `memo_writer = "template"` in `terraform.tfvars`, then:

```powershell
terraform -chdir=infra apply
```

**Step 2. Read what was rejected.** Every rejected note is written to the log with the check it failed.

```powershell
aws logs filter-log-events --log-group-name /aws/lambda/aie-api --filter-pattern '"MEMO_FALLBACK"' --profile portfolio --region us-west-2 --query "events[].message" --output text
```

**Step 3. Decide whose mistake it was.**
- The note really stated a number or made a promise: tighten the model's instructions in `serving/memo.py`.
- The note was honest and the checker misjudged it: fix the check in `serving/checks.py`, and add the note to `serving/evals/bad_memos.json` under `good` so it cannot regress.

**Step 4. Confirm.** Run the evaluation against the model before switching the writer back:

```powershell
python serving\run_evals.py --writer bedrock
```

---

## Drift alarm

**Alarm:** `aie-feature-drift`. The worst feature's drift score went above 0.25.

**What it means:** the users arriving now look unlike the users the model learned from. **It is a warning, not a verdict.** It does not show that the model's answers got worse.

**Step 1. See which feature moved, and by how much.**

```powershell
python scripts\12_drift_check.py
```

**Step 2. Ask what changed upstream.** A new app version, a change in how a feature is recorded, or a campaign that brought in a different kind of user.

**Step 3. Check the model against fresh results before changing anything.** Drift in the inputs is visible at once. Whether the answers got worse can only be seen once outcomes for the new users arrive. Grade the current model on them with `pipeline/evaluate.py`.

**Step 4. Decide.**
- The margin over the benchmarks still holds: record the drift and keep serving.
- The margin is gone: retrain on recent data. The gate decides whether the new model is published.

**What this check cannot see:** it looks at one feature at a time, so a change in how two features move together is missed.

**Measured in a drill (2026-12-22):** the alarm stayed quiet on a clean batch (score 0.00003) and rang 55 seconds after a planted shift (score 3.78).

---

## After any incident

Write down, the same day:
1. What callers experienced, and for how long.
2. The timeline: when it started, when it was noticed, when it was fixed.
3. The cause.
4. One change that would have prevented it or shortened it.

Blame the system, not a person. The record of this project's own drill is `reports/15_incident_drill.json`.
