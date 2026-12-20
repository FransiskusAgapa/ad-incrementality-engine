# park.ps1
# Takes this project's AWS cost to exactly $0 by removing everything the project created.
#
# What it removes:  the two S3 buckets (and the files in them), the catalog database
#                   and table, the Athena workgroup, the SageMaker job role, the model
#                   registry shelf with its model versions, the job log groups, and the
#                   saved pipeline definition.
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
    [string]$AwsProfile = "portfolio",
    [string]$Region = "us-west-2",
    [string]$ModelGroup = "aie-uplift-models",
    [string]$PipelineName = "aie-uplift-training"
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

# Guard 3: never pull the floor out from under a job that is still running (and still billing).
$busyP = aws sagemaker list-processing-jobs --status-equals InProgress --profile $AwsProfile --region $Region --query "length(ProcessingJobSummaries)" --output text 2>$null
$busyT = aws sagemaker list-training-jobs --status-equals InProgress --profile $AwsProfile --region $Region --query "length(TrainingJobSummaries)" --output text 2>$null
if (("$busyP".Trim() -match '^[1-9]') -or ("$busyT".Trim() -match '^[1-9]')) {
    Write-Host "STOPPED: a SageMaker job is still running (processing: $busyP, training: $busyT). Wait for the run to end, then park." -ForegroundColor Red
    exit 1
}

# Pre-step A: empty the registry shelf. AWS refuses to delete a shelf that still holds versions.
# The model files those versions point to live in the data bucket, which is removed below,
# so the versions would point at nothing anyway. The evaluation of every run is kept in git.
$versions = aws sagemaker list-model-packages --model-package-group-name $ModelGroup --profile $AwsProfile --region $Region --query "ModelPackageSummaryList[].ModelPackageArn" --output text 2>$null
if ($LASTEXITCODE -eq 0 -and "$versions".Trim() -and "$versions".Trim() -ne "None") {
    foreach ($arn in ("$versions" -split "\s+" | Where-Object { $_ })) {
        aws sagemaker delete-model-package --model-package-name $arn --profile $AwsProfile --region $Region
        if ($LASTEXITCODE -ne 0) {
            Write-Host "STOPPED at pre-step A: could not remove a model version. Nothing else was removed." -ForegroundColor Red
            exit 1
        }
        Write-Host ("Removed model version " + ($arn -split "/")[-1])
    }
}
else {
    Write-Host "No model versions on the shelf."
}

# Pre-step B: remove the saved pipeline definition (it is free, but parked means nothing is left).
aws sagemaker delete-pipeline --pipeline-name $PipelineName --profile $AwsProfile --region $Region 2>$null | Out-Null
if ($LASTEXITCODE -eq 0) { Write-Host "Removed pipeline definition $PipelineName." } else { Write-Host "No saved pipeline to remove." }

Push-Location $infra
terraform destroy -auto-approve -input=false
$code = $LASTEXITCODE
Pop-Location

if ($code -ne 0) {
    Write-Host "STOPPED at terraform destroy: the error above shows why. Nothing more was removed." -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "PARKED: this project's AWS resources are removed. The account budget alarm is still active." -ForegroundColor Green
Write-Host "Running the idle check to prove it..."

& (Join-Path $PSScriptRoot "idle_check.ps1") -AwsProfile $AwsProfile
