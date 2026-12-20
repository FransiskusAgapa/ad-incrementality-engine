# idle_check.ps1
# Question this answers: "Is anything in the portfolio account billing by the hour right now?"
#
# It only READS. It creates, changes and deletes nothing.
# It counts every kind of resource that charges just for existing, and expects 0 of each.
# Then it reports what is stored in this project's buckets and what that storage costs per month.
#
# Run from anywhere:
#   powershell -NoProfile -ExecutionPolicy Bypass -File "D:\MyPortfolios\ad-incrementality-engine\ops\idle_check.ps1"

param(
    [string]$AwsProfile = "portfolio",
    [string]$Region = "us-west-2",
    [string]$BucketPrefix = "aie-",
    [double]$StoragePricePerGbMonth = 0.023
)

# Each entry: a label, and the AWS CLI call that returns HOW MANY of that thing exist.
$checks = @(
    @{ Name = "SageMaker endpoints (always-on)";  Cmd = @("sagemaker", "list-endpoints", "--query", "length(Endpoints)") },
    @{ Name = "SageMaker notebook instances";     Cmd = @("sagemaker", "list-notebook-instances", "--query", "length(NotebookInstances)") },
    @{ Name = "SageMaker processing jobs running"; Cmd = @("sagemaker", "list-processing-jobs", "--status-equals", "InProgress", "--query", "length(ProcessingJobSummaries)") },
    @{ Name = "SageMaker training jobs running";  Cmd = @("sagemaker", "list-training-jobs", "--status-equals", "InProgress", "--query", "length(TrainingJobSummaries)") },
    @{ Name = "EC2 instances running";            Cmd = @("ec2", "describe-instances", "--filters", "Name=instance-state-name,Values=running", "--query", "length(Reservations[].Instances[])") },
    @{ Name = "EBS volumes";                      Cmd = @("ec2", "describe-volumes", "--query", "length(Volumes)") },
    @{ Name = "Elastic IP addresses";             Cmd = @("ec2", "describe-addresses", "--query", "length(Addresses)") },
    @{ Name = "NAT gateways";                     Cmd = @("ec2", "describe-nat-gateways", "--filter", "Name=state,Values=available", "--query", "length(NatGateways)") },
    @{ Name = "VPC interface endpoints";          Cmd = @("ec2", "describe-vpc-endpoints", "--filters", "Name=vpc-endpoint-type,Values=Interface", "--query", "length(VpcEndpoints)") },
    @{ Name = "Load balancers";                   Cmd = @("elbv2", "describe-load-balancers", "--query", "length(LoadBalancers)") },
    @{ Name = "RDS database instances";           Cmd = @("rds", "describe-db-instances", "--query", "length(DBInstances)") },
    @{ Name = "Secrets Manager secrets";          Cmd = @("secretsmanager", "list-secrets", "--query", "length(SecretList)") }
)

$billing = 0
$unknown = 0

Write-Host ""
Write-Host "================ IDLE CHECK ================"
Write-Host "profile: $AwsProfile   region: $Region"
Write-Host ""
Write-Host "--- things that bill by the hour or month just for existing (want 0 of each) ---"

foreach ($c in $checks) {
    $cmd = $c.Cmd
    $out = & aws @cmd --profile $AwsProfile --region $Region --output text 2>$null
    # A long list comes back from AWS in pages, and the count is printed once per page ("0 0").
    # So accept one or more whole numbers and add them up.
    $parts = @("$out".Trim() -split "\s+" | Where-Object { $_ })
    $bad = @($parts | Where-Object { $_ -notmatch '^\d+$' })
    if ($LASTEXITCODE -ne 0 -or $parts.Count -eq 0 -or $bad.Count -gt 0) {
        Write-Host ("  {0,-34} could not check" -f $c.Name) -ForegroundColor Yellow
        $unknown++
        continue
    }
    $n = 0
    foreach ($part in $parts) { $n += [int]$part }
    if ($n -eq 0) {
        Write-Host ("  {0,-34} 0   ok" -f $c.Name) -ForegroundColor Green
    }
    else {
        Write-Host ("  {0,-34} {1}   <== BILLING" -f $c.Name, $n) -ForegroundColor Red
        $billing += $n
    }
}

Write-Host ""
Write-Host "--- storage in this project's buckets (the only expected idle cost) ---"

$totalBytes = 0
$names = & aws s3api list-buckets --profile $AwsProfile --query "Buckets[?starts_with(Name, '$BucketPrefix')].Name" --output text 2>$null
$buckets = @("$names" -split "\s+" | Where-Object { $_ })

if ($buckets.Count -eq 0) {
    Write-Host "  no buckets starting with '$BucketPrefix' (parked, or not created yet)"
}

foreach ($b in $buckets) {
    $summary = & aws s3 ls "s3://$b" --recursive --summarize --profile $AwsProfile 2>$null
    $objects = 0
    $bytes = 0
    foreach ($line in $summary) {
        if ("$line" -match 'Total Objects:\s*(\d+)') { $objects = [int]$Matches[1] }
        if ("$line" -match 'Total Size:\s*(\d+)') { $bytes = [long]$Matches[1] }
    }
    $totalBytes += $bytes
    $shown = $b -replace '\d{8}(\d{4})', '********$1'
    Write-Host ("  {0,-46} {1,4} files  {2,8:N1} MB" -f $shown, $objects, ($bytes / 1MB))
}

$monthly = ($totalBytes / 1GB) * $StoragePricePerGbMonth
Write-Host ""
Write-Host ("  total stored: {0:N1} MB   ->   about `${1:N4} per month" -f ($totalBytes / 1MB), $monthly)

Write-Host ""
if ($billing -eq 0 -and $unknown -eq 0) {
    Write-Host "VERDICT: PASS. Nothing in this account and region bills by the hour." -ForegroundColor Green
}
elseif ($billing -eq 0) {
    Write-Host "VERDICT: PASS WITH GAPS. Nothing found billing, but $unknown check(s) could not run. Rerun, and treat a repeat as unknown, not as safe." -ForegroundColor Yellow
}
else {
    Write-Host "VERDICT: REVIEW. $billing resource(s) bill while idle. Remove them, or run ops\park.ps1." -ForegroundColor Red
}
Write-Host "============================================"
Write-Host ""

if ($billing -gt 0) { exit 1 }
