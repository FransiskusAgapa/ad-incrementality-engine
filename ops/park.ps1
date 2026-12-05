# park.ps1
# Takes this project's AWS cost to exactly $0 by removing everything the project created.
#
# What it removes:  the two S3 buckets (and the files in them), the catalog database
#                   and table, and the Athena workgroup. Only resources recorded in
#                   this project's own Terraform state (the infra folder).
# What it keeps:    the account's budget alarm (it lives in infra\account-baseline),
#                   every file on the D: drive, and the code in git.
#
# Why this is safe: the data in S3 is a COPY. The original is on the D: drive,
#                   so unpark.ps1 can put everything back.
#
# Run:
#   powershell -NoProfile -ExecutionPolicy Bypass -File "D:\MyPortfolios\ad-incrementality-engine\ops\park.ps1"
# Add -Yes to skip the confirmation question.

param(
    [switch]$Yes,
    [string]$AwsProfile = "portfolio"
)

$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$infra = Join-Path $root "infra"
$localData = Join-Path $root "data\processed\build_full.parquet"

Write-Host ""
Write-Host "================ PARK ================"

# Guard 1: never delete the cloud copy unless the original is still on this machine.
if (-not (Test-Path $localData)) {
    Write-Host "STOPPED: $localData is missing." -ForegroundColor Red
    Write-Host "The S3 copy would be the last copy. Nothing was removed." -ForegroundColor Red
    exit 1
}
Write-Host "Local original found: build_full.parquet is on the D: drive." -ForegroundColor Green

# Guard 2: a destructive command asks before it acts.
if (-not $Yes) {
    Write-Host "This removes the project's buckets, catalog entries and workgroup from AWS."
    $answer = Read-Host "Type PARK to continue"
    if ($answer -ne "PARK") {
        Write-Host "Cancelled. Nothing was removed." -ForegroundColor Yellow
        exit 0
    }
}

Push-Location $infra
terraform destroy -auto-approve -input=false
$code = $LASTEXITCODE
Pop-Location

if ($code -ne 0) {
    Write-Host "STOPPED at terraform destroy: paste the error above to Claude." -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "PARKED: this project's AWS resources are removed. The account budget alarm is still active." -ForegroundColor Green
Write-Host "Running the idle check to prove it..."

& (Join-Path $PSScriptRoot "idle_check.ps1") -AwsProfile $AwsProfile
