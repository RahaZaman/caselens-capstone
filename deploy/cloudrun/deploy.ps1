# Deploy CaseLens to Google Cloud Run (assignment Path 1 shape: Cloud Run + Cloud Logging /
# Monitoring + durable external state). Idempotent: safe to re-run; a re-run is a redeploy.
#
#   powershell -ExecutionPolicy Bypass -File deploy\cloudrun\deploy.ps1 -Project <project-id>
#
# What it creates (all in -Region):
#   Artifact Registry repo  caselens
#   Cloud Storage bucket    <project>-caselens-state   (Litestream replicas + uploaded originals)
#   Service accounts        caselens-api, caselens-sink (least privilege, no keys)
#   Secret Manager secrets  caselens-model-api-key, caselens-session-secret, caselens-ticket-sink-token,
#                           caselens-demo-{reviewer,analyst,reviewer2}-password   (values read from .env)
#   Cloud Run services      caselens-ticket-sink (private, IAM-only) and caselens-api (UI + API)
# Then run deploy\cloudrun\monitoring.ps1 for log-based metrics, uptime check, alerts, dashboard.
param(
    [Parameter(Mandatory = $true)][string]$Project,
    [string]$Region = "us-west1",
    [string]$Bucket = "",
    [switch]$SkipBuild,    # reuse the images already in Artifact Registry
    [switch]$LocalBuild,   # build with Docker Desktop and push, instead of Cloud Build
    [switch]$RequireLogin, # turn the login page back on (default: open site, one guest workspace per browser)
    [int]$RunsPerDay = 60, # whole-site cap on agent runs per 24 h (limits the model API spend)
    [switch]$Private   # do not allow unauthenticated access; reach the UI via `gcloud run services proxy`
)
$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $Root
if (-not $Bucket) { $Bucket = "$Project-caselens-state" }
$Repo = "caselens"
$ApiSa = "caselens-api@$Project.iam.gserviceaccount.com"
$SinkSa = "caselens-sink@$Project.iam.gserviceaccount.com"
$Image = "$Region-docker.pkg.dev/$Project/$Repo"

function Invoke-G {
    # run gcloud; fail loudly on a non-zero exit code
    $ErrorActionPreference = "Continue"  # gcloud reports progress on stderr, which is not an error
    & gcloud @args
    if ($LASTEXITCODE -ne 0) { throw "gcloud $($args -join ' ') failed ($LASTEXITCODE)" }
}
function Test-G {
    # "Continue" matters: under "Stop", PowerShell 5.1 turns redirected stderr into a terminating error
    $ErrorActionPreference = "Continue"
    & gcloud @args 2>$null | Out-Null
    return ($LASTEXITCODE -eq 0)
}
function Invoke-Docker {
    $ErrorActionPreference = "Continue"
    & docker @args
    if ($LASTEXITCODE -ne 0) { throw "docker $($args[0]) failed ($LASTEXITCODE)" }
}

function Get-EnvValue([string]$Name) {
    $line = Get-Content .env | Where-Object { $_ -match "^$Name=" } | Select-Object -First 1
    if (-not $line) { return "" }
    return $line.Substring($Name.Length + 1).Trim()
}

$Provider = Get-EnvValue "LLM_PROVIDER"
$ModelId = Get-EnvValue "MODEL_ID"
if ($Provider -notin "nvidia", "anthropic" -or -not $ModelId) { throw "Set LLM_PROVIDER (nvidia or anthropic) and MODEL_ID in .env; the offline stand-in is not deployed" }

Write-Host "== 1/8 project + APIs"
Invoke-G config set project $Project
Invoke-G services enable run.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com `
    secretmanager.googleapis.com storage.googleapis.com logging.googleapis.com monitoring.googleapis.com iam.googleapis.com

Write-Host "== 2/8 Artifact Registry + state bucket"
if (-not (Test-G artifacts repositories describe $Repo --location $Region)) {
    Invoke-G artifacts repositories create $Repo --repository-format docker --location $Region --description "CaseLens images"
}
if (-not (Test-G storage buckets describe "gs://$Bucket")) {
    Invoke-G storage buckets create "gs://$Bucket" --location $Region --uniform-bucket-level-access --public-access-prevention
}

Write-Host "== 3/8 service accounts (no keys; Cloud Run uses them through the metadata server)"
foreach ($sa in @(@("caselens-api", "CaseLens api (agent, gate, outbox)"), @("caselens-sink", "CaseLens test ticket sink"))) {
    if (-not (Test-G iam service-accounts describe "$($sa[0])@$Project.iam.gserviceaccount.com")) {
        Invoke-G iam service-accounts create $sa[0] --display-name $sa[1]
    }
}
foreach ($sa in $ApiSa, $SinkSa) {
    Invoke-G storage buckets add-iam-policy-binding "gs://$Bucket" --member "serviceAccount:$sa" --role roles/storage.objectAdmin --quiet | Out-Null
}

Write-Host "== 4/8 secrets (values come from your local .env and are never printed)"
$secrets = [ordered]@{
    "caselens-model-api-key"            = "MODEL_API_KEY"
    "caselens-session-secret"           = "SESSION_SECRET"
    "caselens-ticket-sink-token"        = "TICKET_SINK_TOKEN"
    "caselens-demo-reviewer-password"   = "DEMO_REVIEWER_PASSWORD"
    "caselens-demo-analyst-password"    = "DEMO_ANALYST_PASSWORD"
    "caselens-demo-reviewer2-password"  = "DEMO_REVIEWER2_PASSWORD"
}
foreach ($name in $secrets.Keys) {
    $value = Get-EnvValue $secrets[$name]
    if (-not $value) { throw "$($secrets[$name]) is empty in .env" }
    $tmp = New-TemporaryFile
    try {
        [IO.File]::WriteAllText($tmp, $value)   # no trailing newline
        if (Test-G secrets describe $name) { Invoke-G secrets versions add $name --data-file $tmp | Out-Null }
        else { Invoke-G secrets create $name --replication-policy automatic --data-file $tmp | Out-Null }
    } finally { Remove-Item $tmp -Force }
    $who = if ($name -eq "caselens-ticket-sink-token") { @($ApiSa, $SinkSa) } else { @($ApiSa) }
    foreach ($sa in $who) {
        Invoke-G secrets add-iam-policy-binding $name --member "serviceAccount:$sa" --role roles/secretmanager.secretAccessor --quiet | Out-Null
    }
}

if ($LocalBuild) {
    Write-Host "== 5/8 build images locally and push them"
    Invoke-G auth configure-docker "$Region-docker.pkg.dev" --quiet
    Invoke-Docker build --platform linux/amd64 --provenance=false -f deploy/cloudrun/Dockerfile -t "$Image/api:latest" .
    Invoke-Docker build --platform linux/amd64 --provenance=false -f deploy/cloudrun/Dockerfile.ticket-sink -t "$Image/ticket-sink:latest" .
    Invoke-Docker push "$Image/api:latest"
    Invoke-Docker push "$Image/ticket-sink:latest"
} elseif (-not $SkipBuild) {
    Write-Host "== 5/8 build images in Cloud Build (.gcloudignore keeps .env and node_modules out of the upload)"
    Invoke-G builds submit --config deploy/cloudrun/cloudbuild.yaml --substitutions "_REGION=$Region,_REPO=$Repo" .
}

Write-Host "== 6/8 deploy caselens-ticket-sink (private: IAM + bearer token)"
Invoke-G run deploy caselens-ticket-sink --image "$Image/ticket-sink:latest" --region $Region `
    --service-account $SinkSa --no-allow-unauthenticated --ingress all `
    --min-instances 0 --max-instances 1 --cpu 1 --memory 512Mi `
    --set-env-vars "REPLICA_BASE=gs://$Bucket/litestream/ticket-sink" `
    --set-secrets "TICKET_SINK_TOKEN=caselens-ticket-sink-token:latest"
$SinkUrl = (& gcloud run services describe caselens-ticket-sink --region $Region --format "value(status.url)").Trim()
Invoke-G run services add-iam-policy-binding caselens-ticket-sink --region $Region `
    --member "serviceAccount:$ApiSa" --role roles/run.invoker | Out-Null

Write-Host "== 7/8 deploy caselens-api (UI + API + agent worker + outbox)"
# max-instances 1: SQLite has one writer and the run worker / outbox are in-process threads.
# min-instances 1 + no CPU throttling: background threads keep running between requests.
$envVars = @(
    "LLM_PROVIDER=$Provider", "MODEL_ID=$ModelId", "MODEL_EFFORT=medium",
    "REPLICA_BASE=gs://$Bucket/litestream/api", "ORIGINALS_PATH=/mnt/state/originals",
    "TICKET_SINK_URL=$SinkUrl/tickets", "TICKET_SINK_AUDIENCE=$SinkUrl",
    "LOG_FORMAT=json", "COOKIE_SECURE=true", "RUN_TIMEOUT_S=180",
    "OPEN_ACCESS=$(if ($RequireLogin) { 'false' } else { 'true' })", "RUNS_PER_DAY=$RunsPerDay"
) -join ","
$secretVars = @(
    "MODEL_API_KEY=caselens-model-api-key:latest", "SESSION_SECRET=caselens-session-secret:latest",
    "TICKET_SINK_TOKEN=caselens-ticket-sink-token:latest",
    "DEMO_REVIEWER_PASSWORD=caselens-demo-reviewer-password:latest",
    "DEMO_ANALYST_PASSWORD=caselens-demo-analyst-password:latest",
    "DEMO_REVIEWER2_PASSWORD=caselens-demo-reviewer2-password:latest"
) -join ","
$auth = if ($Private) { "--no-allow-unauthenticated" } else { "--allow-unauthenticated" }
Invoke-G run deploy caselens-api --image "$Image/api:latest" --region $Region `
    --service-account $ApiSa $auth --ingress all --execution-environment gen2 `
    --min-instances 1 --max-instances 1 --no-cpu-throttling --cpu 1 --memory 1Gi --timeout 300 `
    --add-volume "name=state,type=cloud-storage,bucket=$Bucket,mount-options=uid=10001;gid=10001;implicit-dirs" `
    --add-volume-mount "volume=state,mount-path=/mnt/state" `
    --set-env-vars $envVars --set-secrets $secretVars

Write-Host "== 8/8 done"
$ApiUrl = (& gcloud run services describe caselens-api --region $Region --format "value(status.url)").Trim()
Write-Host "UI:     $ApiUrl"
Write-Host "Health: $ApiUrl/api/v1/health"
if ($Private) { Write-Host "Private service: run  gcloud run services proxy caselens-api --region $Region --port 8080  and open http://localhost:8080" }
Write-Host "Next:   powershell -ExecutionPolicy Bypass -File deploy\cloudrun\monitoring.ps1 -Project $Project -Region $Region"
