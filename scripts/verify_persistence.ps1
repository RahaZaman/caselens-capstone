# Proves a pending review survives container recreation (deployment persistence).
#
#   powershell -ExecutionPolicy Bypass -File scripts\verify_persistence.ps1
#
# 1. log in as reviewer, create a case, upload fixtures/demo/2-mismatch-no-approval/*
# 2. start a run, poll until status == awaiting_review; note run_id + draft version
# 3. docker compose down        (NO -v: the caselens_data volume must survive)
# 4. docker compose up -d ; wait for /api/v1/health
# 5. assert the same run is still awaiting_review with the same draft version
# 6. approve it; assert exactly one new ticket at ticket-sink (and a replay adds none)
$ErrorActionPreference = "Stop"
$Base = "http://127.0.0.1:8080/api/v1"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Get-EnvValue([string]$Name) {
    $line = Get-Content .env | Where-Object { $_ -match "^$Name=" } | Select-Object -First 1
    if (-not $line) { throw "$Name missing from .env" }
    return $line.Substring($Name.Length + 1)
}

function Get-TicketCount {
    $out = docker compose exec -T api python -c "import httpx,os;print(httpx.get('http://ticket-sink:8001/tickets/count',headers={'Authorization':'Bearer '+os.environ['TICKET_SINK_TOKEN']}).json()['count'])"
    return [int]($out | Select-Object -Last 1)
}

function Wait-Healthy {
    for ($i = 0; $i -lt 60; $i++) {
        try { if ((Invoke-RestMethod "$Base/health").status -eq "ok") { return } } catch {}
        Start-Sleep -Seconds 2
    }
    throw "api did not become healthy"
}

function Send-File($Session, $CaseId, $Path) {
    # Invoke-RestMethod -Form needs PowerShell 7; use curl.exe for multipart so 5.1 works too.
    $cookie = ($Session.Cookies.GetCookies("http://127.0.0.1:8080") | Where-Object Name -eq "caselens_session").Value
    $resp = curl.exe -s -f -H "Cookie: caselens_session=$cookie" -F "file=@$Path" "$Base/cases/$CaseId/evidence"
    if ($LASTEXITCODE -ne 0) { throw "upload failed: $Path" }
    return $resp | ConvertFrom-Json
}

Wait-Healthy
$pw = Get-EnvValue "DEMO_REVIEWER_PASSWORD"
$s = New-Object Microsoft.PowerShell.Commands.WebRequestSession
Invoke-RestMethod "$Base/auth/login" -Method Post -WebSession $s -ContentType "application/json" `
    -Body (@{ username = "reviewer"; password = $pw } | ConvertTo-Json) | Out-Null

$case = Invoke-RestMethod "$Base/cases" -Method Post -WebSession $s -ContentType "application/json" `
    -Body (@{ title = "Persistence check $(Get-Date -Format s)" } | ConvertTo-Json)
$caseId = $case.case_id
foreach ($f in "email.eml", "invoice.pdf", "transactions.csv") {
    Send-File $s $caseId (Join-Path $Root "fixtures\demo\2-mismatch-no-approval\$f") | Out-Null
}
$run = Invoke-RestMethod "$Base/cases/$caseId/runs" -Method Post -WebSession $s
$runId = $run.run_id
Write-Host "case $caseId run $runId queued; waiting for awaiting_review..."
for ($i = 0; $i -lt 150; $i++) {
    $d = Invoke-RestMethod "$Base/cases/$caseId/runs/$runId" -WebSession $s
    if ($d.status -in "awaiting_review", "completed", "failed") { break }
    Start-Sleep -Seconds 2
}
if ($d.status -ne "awaiting_review") { throw "expected awaiting_review, got $($d.status) $($d.error)" }
$version = $d.ticket.version
$before = Get-TicketCount
Write-Host "run $runId awaiting review on draft v$version; tickets at sink: $before"

Write-Host "docker compose down (volumes kept) ..."
docker compose down | Out-Null
docker compose up -d | Out-Null
Wait-Healthy

$d2 = Invoke-RestMethod "$Base/cases/$caseId/runs/$runId" -WebSession $s
if ($d2.status -ne "awaiting_review" -or $d2.ticket.version -ne $version) {
    throw "after restart: status=$($d2.status) version=$($d2.ticket.version) (expected awaiting_review v$version)"
}
Write-Host "after restart: still awaiting_review on v$version (session cookie also still valid)"

$key = "persist-" + [guid]::NewGuid().ToString()
$body = @{ run_id = $runId; draft_version = $version; decision = "approve" } | ConvertTo-Json
$r1 = Invoke-RestMethod "$Base/cases/$caseId/reviews" -Method Post -WebSession $s -ContentType "application/json" -Headers @{ "Idempotency-Key" = $key } -Body $body
$r2 = Invoke-RestMethod "$Base/cases/$caseId/reviews" -Method Post -WebSession $s -ContentType "application/json" -Headers @{ "Idempotency-Key" = $key } -Body $body
if ($r1.review_id -ne $r2.review_id) { throw "idempotent replay returned a different review" }
Start-Sleep -Seconds 6
$after = Get-TicketCount
$d3 = Invoke-RestMethod "$Base/cases/$caseId/runs/$runId" -WebSession $s
if ($after -ne $before + 1) { throw "expected exactly one new ticket, sink count went $before -> $after" }
Write-Host "approved: submission=$($d3.ticket.submission.status) receipt=$($d3.ticket.submission.receipt_id); sink count $before -> $after"
Write-Host "PASS: pending review survived container recreation; approval delivered exactly one ticket."
