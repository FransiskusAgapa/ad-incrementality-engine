# unpark.ps1
# Rebuilds this project's AWS side from code, then proves it works.
#
# Steps, stopping at the first failure:
#   1. terraform apply   recreates the buckets, catalog entries and workgroup
#   2. upload            copies build_full.parquet from the D: drive back into S3
#   3. verify            runs sql\01_baseline_rates.sql in Athena and prints the result
#
# Run:
#   powershell -NoProfile -ExecutionPolicy Bypass -File "D:\MyPortfolios\ad-incrementality-engine\ops\unpark.ps1"

param(
    [string]$AwsProfile = "portfolio"
)

$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$infra = Join-Path $root "infra"
$localData = Join-Path $root "data\processed\build_full.parquet"
$sqlFile = Join-Path $root "sql\01_baseline_rates.sql"

Write-Host ""
Write-Host "================ UNPARK ================"

foreach ($needed in @($localData, $sqlFile)) {
    if (-not (Test-Path $needed)) {
        Write-Host "STOPPED before starting: $needed is missing." -ForegroundColor Red
        exit 1
    }
}

# ---- 1. rebuild from code ----
Write-Host "Step 1 of 3: terraform apply"
Push-Location $infra
terraform apply -auto-approve -input=false
if ($LASTEXITCODE -ne 0) {
    Pop-Location
    Write-Host "STOPPED at step 1 (terraform apply): paste the error above to Claude." -ForegroundColor Red
    exit 1
}
$uri = terraform output -raw build_s3_uri
$db = terraform output -raw glue_database
$wg = terraform output -raw athena_workgroup
Pop-Location

if ($uri -notlike "s3://aie-data-*") {
    Write-Host "STOPPED at step 1: could not read the bucket address from Terraform." -ForegroundColor Red
    exit 1
}

# ---- 2. upload the data ----
Write-Host ""
Write-Host "Step 2 of 3: upload build_full.parquet"
aws s3 cp $localData "${uri}build_full.parquet" --profile $AwsProfile
if ($LASTEXITCODE -ne 0) {
    Write-Host "STOPPED at step 2 (upload): paste the error above to Claude." -ForegroundColor Red
    exit 1
}

# ---- 3. verify with a real query ----
Write-Host ""
Write-Host "Step 3 of 3: verify with the baseline query"
$sql = (Get-Content $sqlFile -Raw).Trim()
$q = aws athena start-query-execution --query-string $sql --work-group $wg --query-execution-context "Database=$db" --profile $AwsProfile --query QueryExecutionId --output text
if (-not $q) {
    Write-Host "STOPPED at step 3: the query did not start. Paste the error above to Claude." -ForegroundColor Red
    exit 1
}

do {
    Start-Sleep 2
    $e = aws athena get-query-execution --query-execution-id $q --profile $AwsProfile --output json | ConvertFrom-Json
    $state = $e.QueryExecution.Status.State
    Write-Host "status: $state"
} while ($state -in "QUEUED", "RUNNING")

if ($state -ne "SUCCEEDED") {
    Write-Host "STOPPED at step 3: QUERY $state : $($e.QueryExecution.Status.StateChangeReason)" -ForegroundColor Red
    exit 1
}

$rows = (aws athena get-query-results --query-execution-id $q --profile $AwsProfile --output json | ConvertFrom-Json).ResultSet.Rows
$header = $rows[0].Data.VarCharValue
$rows | Select-Object -Skip 1 | ForEach-Object {
    $o = [ordered]@{}
    for ($i = 0; $i -lt $header.Count; $i++) { $o[$header[$i]] = $_.Data[$i].VarCharValue }
    [pscustomobject]$o
} | Format-Table -AutoSize | Out-Host

Write-Host "UNPARKED: rebuilt from code, data uploaded, query verified." -ForegroundColor Green
Write-Host "Expected rates: holdout 0.1931 / 3.8036, ad group 0.3083 / 4.8473 (conversion / visit)."
Write-Host "========================================"
Write-Host ""
