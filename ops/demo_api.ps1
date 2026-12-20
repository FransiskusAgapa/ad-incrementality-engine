# demo_api.ps1
# Calls the live who-to-target API the way a customer's program would, and saves the evidence.
#
# What it does, in order:
#   1. GET  /health                 is the service up, and which table is it reading
#   2. POST /plan                   a real question: 20 percent budget, 1,000,000 users
#   3. POST /plan with no secret    must be refused with 401
#   4. POST /plan with 150 percent  must be refused with 400
#   5. 20 quick requests            the rate limit should refuse some with 429 (the cost cap at work)
#
# The API address and the secret are read from Terraform's outputs. The secret is never printed.
# Cost: a few dozen requests, a tiny fraction of a cent.
#
# Run (the project must be unparked and one pipeline run must have passed the gate):
#   powershell -NoProfile -ExecutionPolicy Bypass -File "D:\MyPortfolios\ad-incrementality-engine\ops\demo_api.ps1"

$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$infra = Join-Path $root "infra"

$url = terraform "-chdir=$infra" output -raw api_url 2>$null
$token = terraform "-chdir=$infra" output -raw api_token 2>$null
if (-not $url -or -not $token -or $url -notlike "https://*") {
    Write-Host "STOPPED: no API address in Terraform's outputs. The project is parked. Run ops\unpark.ps1 first." -ForegroundColor Red
    exit 1
}

function Get-Status {
    param([string]$Method, [string]$Uri, [hashtable]$Headers = @{}, [string]$Body = $null)
    try {
        if ($Body) {
            $r = Invoke-WebRequest -Method $Method -Uri $Uri -Headers $Headers -Body $Body -ContentType "application/json" -UseBasicParsing
        }
        else {
            $r = Invoke-WebRequest -Method $Method -Uri $Uri -Headers $Headers -UseBasicParsing
        }
        return [int]$r.StatusCode
    }
    catch {
        if ($_.Exception.Response) { return [int]$_.Exception.Response.StatusCode }
        return -1
    }
}

$secret = @{ "x-api-key" = $token }
$question = '{"top_percent": 20, "audience_size": 1000000}'

Write-Host ""
Write-Host "================ LIVE API DEMO ================"

# ---- 1. health ----
Write-Host ""
Write-Host "1. GET /health" -ForegroundColor Cyan
try {
    $health = Invoke-RestMethod -Method Get -Uri "$url/health"
}
catch {
    Write-Host "STOPPED at call 1: the API did not answer. Status: $([int]$_.Exception.Response.StatusCode). If it is 503, no model has passed the gate since the last unpark." -ForegroundColor Red
    exit 1
}
Write-Host "   status: $($health.status) | rows in table: $($health.rows) | model: $($health.learner) | memo writer: $($health.memo_writer)"

# ---- 2. a real question ----
Write-Host ""
Write-Host "2. POST /plan  $question" -ForegroundColor Cyan
$watch = [Diagnostics.Stopwatch]::StartNew()
$plan = Invoke-RestMethod -Method Post -Uri "$url/plan" -Headers $secret -ContentType "application/json" -Body $question
$ms = $watch.ElapsedMilliseconds
Write-Host "   answered in $ms ms"
Write-Host "   target top:      $($plan.plan.top_percent)% of users ($($plan.plan.users_targeted) users)"
Write-Host "   extra visits kept: $($plan.plan.kept_pct)%  (95% range $($plan.plan.shown_ci_low)% to $($plan.plan.shown_ci_high)%)"
Write-Host "   ad volume cut:   $($plan.plan.ad_volume_cut_pct)%"
Write-Host "   memo writer:     $($plan.memo_writer) | every memo check passed: $($plan.memo_checks.all_passed)"
Write-Host ""
Write-Host "   MEMO:" -ForegroundColor Green
Write-Host "   $($plan.memo)"

# ---- 3 and 4. requests that must be refused ----
Write-Host ""
Write-Host "3. POST /plan with no secret (expect 401)" -ForegroundColor Cyan
$noSecret = Get-Status -Method Post -Uri "$url/plan" -Body $question
Write-Host "   status: $noSecret"

Write-Host ""
Write-Host "4. POST /plan asking for 150 percent (expect 400)" -ForegroundColor Cyan
$badRequest = Get-Status -Method Post -Uri "$url/plan" -Headers $secret -Body '{"top_percent": 150}'
Write-Host "   status: $badRequest"

# ---- 5. the rate limit ----
Write-Host ""
Write-Host "5. 20 quick requests to /health (the rate limit should refuse some with 429)" -ForegroundColor Cyan
$codes = 1..20 | ForEach-Object { Get-Status -Method Get -Uri "$url/health" }
$ok = @($codes | Where-Object { $_ -eq 200 }).Count
$limited = @($codes | Where-Object { $_ -eq 429 }).Count
Write-Host "   answered: $ok | refused by the rate limit (429): $limited | other: $(20 - $ok - $limited)"

# ---- evidence ----
$evidence = [ordered]@{
    created_at_utc     = (Get-Date).ToUniversalTime().ToString("s") + "Z"
    health             = $health
    question           = ($question | ConvertFrom-Json)
    answer_ms          = $ms
    answer             = $plan
    refused_no_secret  = $noSecret
    refused_bad_input  = $badRequest
    burst_of_20        = [ordered]@{ answered = $ok; refused_429 = $limited; other = (20 - $ok - $limited) }
}
$file = Join-Path $root "reports\12_api_demo.json"
$evidence | ConvertTo-Json -Depth 8 | Out-File -Encoding utf8 $file

Write-Host ""
$pass = ($noSecret -eq 401) -and ($badRequest -eq 400) -and ($plan.memo_checks.all_passed -eq $true)
if ($pass) {
    Write-Host "API DEMO PASSED: real answer returned, bad requests refused. Evidence: reports\12_api_demo.json" -ForegroundColor Green
}
else {
    Write-Host "API DEMO FAILED: a call did not return what it should. Compare the statuses above with the expected ones." -ForegroundColor Red
    exit 1
}
Write-Host "==============================================="
Write-Host ""
