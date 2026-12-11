# Cloud Logging / Monitoring for CaseLens on Cloud Run. Run after deploy.ps1.
#
#   powershell -ExecutionPolicy Bypass -File deploy\cloudrun\monitoring.ps1 -Project <id> [-Email you@example.com]
#
# Creates:
#   - log-based metrics from the api's structured JSON logs (app/observability.py):
#       caselens_guardrail_events
#       caselens_run_failures
#       caselens_llm_calls
#       caselens_tickets_delivered
#   - an uptime check on /api/v1/health (skipped with -Private deployments)
#   - alert policies: run failures, uptime check failing  (email channel if -Email is given)
#   - a dashboard: requests, latency, instances, guardrail events, LLM calls, failures
param(
    [Parameter(Mandatory = $true)][string]$Project,
    [string]$Region = "us-west1",
    [string]$Email = "",
    [switch]$Private
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
# "Continue" matters: under "Stop", PowerShell 5.1 turns gcloud's stderr into a terminating error
function Invoke-G { $ErrorActionPreference = "Continue"; & gcloud @args; if ($LASTEXITCODE -ne 0) { throw "gcloud $($args -join ' ') failed" } }
function Test-G { $ErrorActionPreference = "Continue"; & gcloud @args 2>$null | Out-Null; return ($LASTEXITCODE -eq 0) }

$base = 'resource.type="cloud_run_revision" AND resource.labels.service_name="caselens-api" AND jsonPayload.event="run_event"'
$metrics = [ordered]@{
    "caselens_guardrail_events"  = "$base AND jsonPayload.event_type=""guardrail"""
    "caselens_run_failures"      = "$base AND jsonPayload.summary:""Run failed"""
    "caselens_llm_calls"         = "$base AND jsonPayload.event_type=""llm_call"""
    "caselens_tickets_delivered" = "$base AND jsonPayload.event_type=""submission"" AND jsonPayload.summary:""delivered"""
}
Write-Host "== log-based metrics"
foreach ($m in $metrics.Keys) {
    # passed as a file: PowerShell 5.1 strips the double quotes inside command-line arguments
    $cfg = New-TemporaryFile
    try {
        $json = @{ description = "CaseLens $m"; filter = $metrics[$m]; metricDescriptor = @{ metricKind = "DELTA"; valueType = "INT64" } } | ConvertTo-Json
        [IO.File]::WriteAllText($cfg.FullName, $json)
        $verb = if (Test-G logging metrics describe $m --project $Project) { "update" } else { "create" }
        Invoke-G logging metrics $verb $m --project $Project --config-from-file $cfg.FullName
    } finally { Remove-Item $cfg.FullName -Force }
}

$channels = @()
if ($Email) {
    Write-Host "== email notification channel"
    $existing = (& gcloud beta monitoring channels list --project $Project --filter "labels.email_address=$Email" --format "value(name)")
    if ($existing) { $channels = @($existing | Select-Object -First 1) }
    else { $channels = @((& gcloud beta monitoring channels create --project $Project --type email --display-name "CaseLens alerts" --channel-labels "email_address=$Email" --format "value(name)")) }
}

$ApiUrl = (& gcloud run services describe caselens-api --project $Project --region $Region --format "value(status.url)").Trim()
$hostName = $ApiUrl -replace "^https://", ""
if (-not $Private) {
    Write-Host "== uptime check on $ApiUrl/api/v1/health"
    $have = (& gcloud monitoring uptime list-configs --project $Project --filter "displayName=caselens-health" --format "value(name)")
    if (-not $have) {
        Invoke-G monitoring uptime create caselens-health --project $Project --resource-type uptime-url `
            --resource-labels "host=$hostName,project_id=$Project" --path /api/v1/health --protocol https --period 5
    }
}

Write-Host "== alert policies"
$policyFiles = @("alert-run-failures.json")
if (-not $Private) { $policyFiles += "alert-uptime.json" }
foreach ($f in $policyFiles) {
    $policy = Get-Content $f -Raw | ConvertFrom-Json
    $existing = (& gcloud monitoring policies list --project $Project --format "value(displayName)")
    if ($existing -contains $policy.displayName) { Write-Host "  exists: $($policy.displayName)"; continue }
    $args2 = @("monitoring", "policies", "create", "--project", $Project, "--policy-from-file", $f)
    if ($channels) { $args2 += @("--notification-channels", ($channels -join ",")) }
    Invoke-G @args2
}

Write-Host "== dashboard"
$dash = (& gcloud monitoring dashboards list --project $Project --format "value(displayName)")
if ($dash -notcontains "CaseLens") { Invoke-G monitoring dashboards create --project $Project --config-from-file dashboard.json }
Write-Host "Done. Console: https://console.cloud.google.com/monitoring/dashboards?project=$Project"
Write-Host "Logs:    https://console.cloud.google.com/logs/query;query=jsonPayload.event%3D%22run_event%22?project=$Project"
