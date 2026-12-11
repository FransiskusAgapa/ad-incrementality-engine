# rehearse_local.ps1
# Runs the three pipeline stations (prepare, train, grade) on THIS machine, at full size.
# It uses no AWS service and costs nothing. It can be left running unattended.
#
# Why: it shows what the pipeline's gate will say before a paid cloud run,
#      and it answers the open question about conversions.
#
# Three rehearsals, stopping at the first failure:
#   A. visit,      2 million training users   -> preview of the full cloud run
#   B. conversion, 2 million training users   -> same recipe, rarer outcome
#   C. conversion, 8 million training users   -> does more data rescue the rare outcome?
#
# Results are copied to reports\09_pipeline_runs\ so they are kept in git.
#
# Run:
#   powershell -NoProfile -ExecutionPolicy Bypass -File "D:\MyPortfolios\ad-incrementality-engine\ops\rehearse_local.ps1"
# Add -SkipBig to leave out rehearsal C.

param(
    [switch]$SkipBig
)

$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"
$base = "data\pipeline_local"
$reports = "reports\09_pipeline_runs"
$total = [Diagnostics.Stopwatch]::StartNew()

if (-not (Test-Path $py)) {
    Write-Host "STOPPED before starting: $py is missing." -ForegroundColor Red
    exit 1
}
New-Item -ItemType Directory -Force $reports | Out-Null

function Invoke-Stage {
    param([string]$Label, [string[]]$Arguments)
    Write-Host ""
    Write-Host ">>> $Label" -ForegroundColor Cyan
    $watch = [Diagnostics.Stopwatch]::StartNew()
    & $py @Arguments
    if ($LASTEXITCODE -ne 0) {
        Write-Host "STOPPED at: $Label . Paste the lines above to Claude." -ForegroundColor Red
        exit 1
    }
    Write-Host ("    finished in {0:N1} minutes" -f $watch.Elapsed.TotalMinutes)
}

function Invoke-Rehearsal {
    param([string]$Name, [string]$DataFolder, [string]$Outcome)
    $model = "$base\$Name\model"
    $evaluation = "$base\$Name\evaluation"
    Invoke-Stage "$Name : TRAIN ($Outcome)" @("pipeline\train.py", "--train-dir", "$base\$DataFolder\train", "--model-dir", $model, "--outcome", $Outcome)
    Invoke-Stage "$Name : GRADE" @("pipeline\evaluate.py", "--model-dir", $model, "--val-dir", "$base\$DataFolder\val", "--output-dir", $evaluation)
    Copy-Item "$evaluation\evaluation.json" "$reports\local_$Name.json" -Force
    if ($Outcome -eq "visit") {
        Invoke-Stage "$Name : PLAN (targeting table)" @("pipeline\plan.py", "--model-dir", $model, "--val-dir", "$base\$DataFolder\val", "--output-dir", "$base\$Name\plan")
        Copy-Item "$base\$Name\plan\targeting_table.json" "reports\10_targeting_table.json" -Force
    }
}

Write-Host ""
Write-Host "================ LOCAL REHEARSAL (no AWS, no cost) ================"

# ---- standard size: the same 2 million / 2 million split the cloud run will use ----
Invoke-Stage "PREPARE standard size (2 million train, 2 million graded)" @("pipeline\process.py", "--input-dir", "data\processed", "--train-dir", "$base\std\train", "--val-dir", "$base\std\val", "--report-dir", "$base\std\report", "--sample-fraction", "1.0")
Invoke-Rehearsal "visit_2m" "std" "visit"
Invoke-Rehearsal "conversion_2m" "std" "conversion"

# ---- big: 8 million training users, to give the rare outcome more events ----
$names = @("visit_2m", "conversion_2m")
if (-not $SkipBig) {
    Invoke-Stage "PREPARE big (8 million train, 2 million graded)" @("pipeline\process.py", "--input-dir", "data\processed", "--train-dir", "$base\big\train", "--val-dir", "$base\big\val", "--report-dir", "$base\big\report", "--train-rows", "8000000", "--val-rows", "2000000")
    Invoke-Rehearsal "conversion_8m" "big" "conversion"
    $names += "conversion_8m"
}

# ---- summary ----
Write-Host ""
Write-Host "================ REHEARSAL SUMMARY ================"
$rows = foreach ($name in $names) {
    $e = Get-Content "$reports\local_$name.json" -Raw | ConvertFrom-Json
    [pscustomobject]@{
        rehearsal        = $name
        outcome          = $e.outcome
        graded_users     = $e.graded_rows
        learner_qini     = $e.qini.model_reweighted
        response_qini    = $e.qini.response_reweighted
        margin           = $e.gate.margin
        margin_ci_low    = $e.gate.margin_ci_low
        margin_ci_high   = $e.gate.margin_ci_high
        gate_at_bar_zero = $(if ($e.gate.margin_ci_low -ge 0) { "YES, register" } else { "NO, refuse" })
    }
}
$rows | Format-Table -AutoSize | Out-String -Width 220 | Write-Host
Write-Host ("Total time: {0:N1} minutes. Results saved in $reports" -f $total.Elapsed.TotalMinutes)
Write-Host "===================================================="
Write-Host ""
