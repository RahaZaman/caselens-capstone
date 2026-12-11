# CaseLens

**A review workspace for suspicious emails and invoice changes.**
CSCI 599 — Assignment 4 Final Capstone

An accounts-payable reviewer receives an invoice that looks familiar but asks for different
payment details. The email, the invoice and the approved vendor record each tell only part of
the story. CaseLens puts them into one case, runs an agent that plans and revises its checks,
retrieves targeted evidence until the question is settled (or an explicit gap is declared), and
writes a report in which every claim cites a source location. A human reviewer then edits,
rejects or approves a redacted ticket; only an approved version is sent to the test ticket service.

> Example output: *"The invoice lists account ending 9942 (E2, p. 1); the approved vendor record
> lists 4821 (VR, row 4). No approval for this change was found."*

> **Status (2026-12-10):** backend, agent, guardrails, frontend, tests (59 passing), CI and the
> eval/adversarial harnesses are implemented. The app is deployed on Google Cloud Run and also runs
> locally with Docker Compose. The evaluation and the four adversarial runs used the real model on
> NVIDIA NIM; results are in `EVALUATION_REPORT.md`.

---

## Contents

1. [Architecture](#architecture)
2. [Advanced features](#advanced-features)
3. [Guardrails](#guardrails)
4. [Setup and run](#setup-and-run)
5. [Configuration](#configuration)
6. [How the repository works](#how-the-repository-works)
7. [Testing and CI](#testing-and-ci)
8. [Deployment](#deployment)
9. [Evaluation](#evaluation)
10. [Capability-to-Code Map](#capability-to-code-map)
11. [Repository layout](#repository-layout)
12. [Scope and limitations](#scope-and-limitations)
13. [Deliverables](#deliverables)

---

## Architecture

Two deployments of the same code (details in [Deployment](#deployment)):

**Google Cloud Run (primary)** — `deploy/cloudrun/`

```
 browser ─HTTPS─► caselens-api (Cloud Run, 1 instance, always-on CPU)
                    FastAPI: React UI + /api/v1 + policy gate + run worker + outbox
                    ├─ LangGraph graph ──► NVIDIA NIM (Nemotron 3.5 Super)  secrets: Secret Manager
                    ├─ /data/cases.db, /data/checkpoints.db ──Litestream (1 s)──► gs://<bucket>/litestream/api
                    ├─ uploaded originals ──Cloud Storage FUSE──► gs://<bucket>/originals
                    ├─ structured JSON logs ──► Cloud Logging ──► log-based metrics, alerts, dashboard
                    └─ outbox ──(IAM ID token + bearer token + Idempotency-Key)──► caselens-ticket-sink
                                                                (Cloud Run, private, Litestream-backed)
```

**Docker Compose (local development and tests)**

```
 browser ──► web (nginx + React build, 127.0.0.1:8080)
               │  /api proxied internally
               ▼
             api (FastAPI + Pydantic) ── policy gate: case access, review authorization, idempotency
               ├─ run worker thread ──► LangGraph graph ──► NVIDIA NIM (Nemotron 3.5 Super)
               │                          └─ case-scoped tools ──► SQLite FTS5 (evidence + reference)
               ├─ outbox dispatcher ──(bearer token, Idempotency-Key)──► ticket-sink (dedupes)
               └─ volume caselens_data: /data/cases.db, /data/checkpoints.db, /data/originals/
```

The graph **proposes** a ticket; only the API policy gate can **send** one, and only after an
authorized human review. The model receives scoped synthetic excerpts and holds no ticket credentials.

**Agent graph** (`api/app/agent/graph.py`):

```
load_evidence → plan ─┬→ execute_check → assess ─┬→ execute_check   (next deterministic comparator)
                      ├→ retrieve ──────→ assess ├→ retrieve        (verify_authorized_change: agentic RAG loop)
                      └→ synthesize ←────────────┘                  (no pending checks, or time budget spent)
synthesize → verify_citations ─┬→ draft_ticket → human_review (interrupt) ⟲ edit → new version
                               └→ finalize ◄──────────────────── approve / reject
```

What the model decides and what code decides:

| Step | Model (LLM) | Code |
|---|---|---|
| `plan` | which catalog checks to run, in what order, why | schema enum = catalog only; policy floor always adds the 3 core checks |
| `execute_check` | — | deterministic comparators against VR / CA / the case CSV (`agent/checks.py`) |
| `assess` | after a failed check: add / drop checks, with a reason (`PlanRevision`) | floor re-applied: a failed bank check always forces `verify_authorized_change`; core checks can't be dropped |
| `retrieve` | which source to search, with which query; when the result is enough; which records to cite | tools bound to the case; citations to records the tools never returned are dropped; the cited CA row is re-validated against POL §3 |
| `synthesize` | risk, summary, findings / counterevidence / unknowns with citations | risk floor: the model can raise the risk, never lower it below what failed checks imply |
| `verify_citations` | — | every claim's value must appear in its cited chunk, or the claim moves to unknowns |
| `draft_ticket` / `human_review` | — | redaction + strict schema; only a human decision through the gate can send |

| Layer | Choice | Why |
|---|---|---|
| Frontend | React 19, TypeScript, Vite, Tailwind | Reviewer compares each finding with its cited source and sees the exact ticket before approving |
| API | FastAPI + Pydantic | Request validation before any side effect; typed contract shared with the UI |
| Orchestration | LangGraph + `SqliteSaver` | Durable checkpoints; `interrupt()` / `Command(resume=…)` is the course-canonical HITL pattern |
| LLM | `nvidia/nemotron-3.5-super-vl-120b-a12b` on NVIDIA NIM (free developer tier) | Tool calling and JSON-schema output in 1–7 s per short call in our probe of the hosted models; no per-token charge. The provider sits behind one interface (`llm/base.py`), so Claude also works by changing `.env` |
| Retrieval | SQLite FTS5 (BM25) | Decisive tokens are exact identifiers (account last4, invoice ids, domains); no embedding service needed |
| Storage | SQLite on a named Docker volume | Single-host deployment; survives container recreation |
| Ticket target | Local `ticket-sink` service | Safe stand-in for a real ticketing system; deduplicates deliveries |

---

## Advanced features

| # | Feature (course menu) | What the demo shows |
|---|---|---|
| 1 | **Multi-step planning with self-correction** | A normal invoice passes the planned checks. A mismatched payee fails `bank_account_match`; the trace shows a plan revision inserting `verify_authorized_change`. Policy code guarantees that check can't be dropped. |
| 2 | **Agentic RAG with iterative retrieval** | A first lookup can't resolve the change; the agent judges the result insufficient, issues a targeted query against the change-approvals log, and ends with a cited conclusion or an explicit evidence gap. |
| 3 | **Human-in-the-loop approval** | Ticket v1 → reviewer edits → v2. Zero submissions until v2 is approved; one receipt after a retry with the same Idempotency-Key. A rejection sends nothing. A pending review survives `docker compose down && up`. |

---

## Guardrails

All enforced in code or architecture; none rely on prompt instructions.

| # | Guardrail | Defends against |
|---|---|---|
| G1 | Upload validation: extension + magic bytes, size (413), type (415), structure (422) | Malicious / unsupported files |
| G2 | Case-scoped tools (closure-bound case id, SQL scope, access log) | Cross-case data access |
| G3 | Inert evidence: HTML stripped, links defanged, instruction-like text flagged; no network/send tools | Prompt injection via evidence, link visits |
| G4 | Deterministic policy floors (approval record required for bank changes; vendor notes never policy) | "Skip approval" injections, model drift |
| G5 | Citation verifier: claims whose value isn't in the cited chunk move to unknowns | Hallucinated / unsupported claims |
| G6 | Ticket redaction + strict schema; destination fixed in config | Data leakage, destination tampering |
| G7 | Approval gate: authz, version binding, payload hash, idempotency, transactional outbox | Unapproved or duplicate submissions |
| G8 | Rate limits; iteration and wall-clock budgets | Runaway cost, abuse |
| G9 | Capability isolation: only the outbox holds the ticket-sink token | Tool misuse by a compromised agent |

The UI adds defense in depth: evidence is rendered as text only and nginx sends a strict CSP.

---

## Setup and run

**Prerequisites:** Git, Docker with Compose v2 (Docker Desktop on Windows/macOS), and an
NVIDIA API key for real runs (free, from <https://build.nvidia.com>). Images pin Python 3.12 and Node 22;
nothing else needs to be installed on the host.

```powershell
git clone <repo-url> caselens; cd caselens
Copy-Item .env.example .env        # macOS/Linux: cp .env.example .env
# edit .env: MODEL_API_KEY, SESSION_SECRET, TICKET_SINK_TOKEN, the three DEMO_*_PASSWORD values
#   (no key yet? set LLM_PROVIDER=offline for a deterministic dry run of the whole UI)

docker compose build
docker compose up -d               # the api seeds users + reference data on startup (idempotent)
docker compose ps                  # web, api (healthy), ticket-sink
```

Open <http://localhost:8080>. There is no login page: with `OPEN_ACCESS=true` (the `.env.example`
default) each browser gets its own guest workspace.
Demo inputs live in `fixtures/demo/` (normal / mismatch without approval / mismatch with
approval) and `fixtures/adversarial/A1..A4`; upload `email.eml`, `invoice.pdf` and
`transactions.csv` from one folder, then press **Run investigation**.

| Task | Command |
|---|---|
| Tests (FakeLLM, no key, no cost) | `docker compose run --rm api pytest -q` |
| Free rules-only eval | `docker compose run --rm api python -m evals.run --modes rules` |
| Full eval (real model; about 30 min on the free tier) | `docker compose run --rm api python -m evals.run` → `artifacts/evals/<timestamp>/` |
| Eval smoke test (3 cases, 1 repeat) | `docker compose run --rm api python -m evals.run --limit 3 --repeats 1` |
| Adversarial runs (stack running, real model) | `docker compose run --rm api python -m evals.adversarial` → `artifacts/evals/adversarial_logs.json` |
| Persistence check | `powershell -ExecutionPolicy Bypass -File scripts\verify_persistence.ps1` |
| Re-seed explicitly | `docker compose run --rm api python -m app.seed_demo` |
| Regenerate fixtures | `docker compose run --rm -v "${PWD}/fixtures:/app/fixtures" api python fixtures/generate.py --seed 599` |
| Logs | `docker compose logs -f api` |
| Stop (keep data) | `docker compose down` |
| Reset all data | `docker compose down -v` |

**Frontend only (no backend):**

```bash
cd web
npm install
npm run dev:mock     # http://localhost:5173 — in-browser mock API, synthetic data
npm run dev          # same UI, proxied to a FastAPI on localhost:8000
```

**Open access.** A guest is a real server-side reviewer account with a signed session cookie, so
removing the login page does not remove the guardrails: a guest sees and approves only the cases
created in that browser (404 otherwise), and nothing is sent without an approval. Because anyone
can open the site, `RUNS_PER_DAY` caps agent runs for the whole site. Clearing cookies starts a
new, empty workspace. Set `OPEN_ACCESS=false` to require a login.

Demo users, for the 403 / 404 demos, sign in at `/login` (created by the seed): `reviewer` (reviews and approves), `analyst` (can create cases
and run investigations but gets **403** on review), `reviewer2` (a different reviewer; gets
**404** on other people's cases).

---

## Configuration

All configuration is server-side, in `.env` (read by `api/app/config.py`). Nothing security-relevant
comes from request bodies or model output.

| Variable | Default | Purpose |
|---|---|---|
| `LLM_PROVIDER` | `nvidia` | `nvidia` = NVIDIA NIM; `anthropic` = Claude; `offline` = deterministic stand-in for UI dry runs / CI (never used for reported results; `evals.adversarial` refuses to run with it) |
| `MODEL_ID` | `nvidia/nemotron-3.5-super-vl-120b-a12b` | model name at the chosen provider |
| `MODEL_API_KEY` | — | API key for the chosen provider (api container only) |
| `MODEL_BASE_URL` | `https://integrate.api.nvidia.com/v1` | NIM endpoint (`nvidia` only) |
| `MODEL_CALLS_PER_MINUTE` | `35` | client-side throttle for the free tier (`nvidia` only) |
| `MODEL_EFFORT` | `medium` | `output_config.effort` (`anthropic` only) |
| `MAX_ITERATIONS` | `4` | max plan revisions per run |
| `RUN_TIMEOUT_S` | `180` | wall-clock budget before remaining checks are skipped with an explicit gap |
| `MAX_RETRIEVAL_STEPS` | `3` | search turns in the retrieval loop (plus one closing turn) |
| `OPEN_ACCESS` | `false` (`true` in `.env.example`) | no login page; each browser gets its own guest workspace |
| `RUNS_PER_DAY` | `60` | whole-site cap on runs per 24 h while `OPEN_ACCESS=true` (429); `0` = no cap |
| `SESSION_SECRET` | — | signs the session cookie |
| `DEMO_REVIEWER_PASSWORD`, `DEMO_ANALYST_PASSWORD`, `DEMO_REVIEWER2_PASSWORD` | — | seeded demo users (argon2-hashed) |
| `MAX_UPLOAD_BYTES` | `5242880` | 413 above this |
| `RUNS_PER_MINUTE`, `UPLOADS_PER_MINUTE` | `5`, `20` | per-user rate limits (429) |
| `TICKET_SINK_URL` | `http://ticket-sink:8001/tickets` | fixed ticket destination |
| `TICKET_SINK_TOKEN` | — | shared secret between the outbox and ticket-sink |
| `DATA_DIR` | `/data` | SQLite databases and originals (the `caselens_data` volume) |
| `STATIC_DIR` | — | Cloud Run: serve the built React UI from FastAPI |
| `ORIGINALS_PATH` | `$DATA_DIR/originals` | Cloud Run: Cloud Storage FUSE mount for uploaded originals |
| `LOG_FORMAT` | `text` | `json` = structured logs for Cloud Logging |
| `TICKET_SINK_AUDIENCE` | — | Cloud Run: ticket-sink URL; the outbox sends an IAM ID token for it |
| `COOKIE_SECURE` | `false` | `true` behind HTTPS (Cloud Run) |
| `REPLICA_BASE` | — | Cloud Run: Litestream replica location, e.g. `gs://<bucket>/litestream/api` |

---

## How the repository works

A request's path through the system:

1. **Session.** With open access the UI calls `POST /api/v1/auth/guest`, which creates a guest
   reviewer for this browser; otherwise `POST /auth/login` checks the argon2 hash. Both set a signed,
   HttpOnly, SameSite=Lax session cookie (`routes/auth.py`, `auth.py`).
2. **Case + upload.** `POST /cases`, then `POST /cases/{id}/evidence` per file. The upload is
   validated (G1), parsed into fields with locators (`ingest/eml.py`, `pdf.py`, `csvfile.py`), made
   inert (G3: HTML stripped, links defanged, long account numbers masked, instruction-like text
   flagged), stored under `/data/originals/<case>/<E#>.<ext>`, and chunked into SQLite FTS5.
3. **Run.** `POST /cases/{id}/runs` snapshots the evidence ids + sha256 and queues a run (202).
   The single worker thread (`worker.py`) claims it and invokes the LangGraph graph with
   `thread_id = run_id`; each node checkpoints to `/data/checkpoints.db` and publishes progress to
   `runs.result_json` + `run_events`, which the UI polls (`GET /cases/{id}/runs/{run_id}`).
4. **Pause.** On `escalate`, `draft_ticket` stores redacted v1 and `human_review` calls
   `interrupt()`. The run is `awaiting_review`; nothing has been sent.
5. **Review.** `POST /cases/{id}/reviews` (with `Idempotency-Key`) goes through the policy gate
   (`policy/gate.py`): 404 → 403 → idempotent replay / 409 → stale 409 → 422, then one transaction
   writes the review, the draft status and (on approve) an outbox row. The gate then resumes the
   graph with `Command(resume=…)`; an edit loops back to `human_review` with v+1.
6. **Delivery.** The outbox thread (`outbox.py`) re-checks the payload hash against the approved
   draft and POSTs to ticket-sink with a stable `Idempotency-Key`; ticket-sink dedupes, so a retry
   after a timeout still yields exactly one ticket.
7. **Restart.** On startup the worker continues runs left `running` from their last checkpoint and
   re-delivers review decisions that were committed but not yet applied to the graph.

---

## Testing and CI

`docker compose run --rm api pytest -q` runs 59 tests with `FakeLLM` (no key, no cost):

| Module | Covers |
|---|---|
| `test_parsers.py` | eml / pdf / csv fields + locators; HTML stripping, link defanging, masking; injection flags on A1/A3/A4 |
| `test_upload.py` | 413, 415 (exe, fake pdf, binary eml), 422 (bad header, no From, empty, PDF with JavaScript), 429; nothing stored on rejection |
| `test_isolation.py` | 404 across users; scoped search never returns another case; tool schemas have no scope parameter; tool access log shows only the bound case |
| `test_open_access.py` | guest endpoint off unless enabled; a guest can run and approve its own case; guests get 404 on each other's cases; no password login for guests; site-wide daily run cap |
| `test_nvidia_llm.py` | NIM adapter: message translation, schema repair, retry on 429 / 503, invented tool arguments dropped |
| `test_agent.py` | plan revision adds `verify_authorized_change`; two-step retrieval ending in a gap; approved change → no_action; policy floor beats a model revision that drops the check; risk floor beats a model `no_action`; invented retrieval citations rejected |
| `test_guardrails.py` | `minimum_risk`, `enforce_plan_floor`, citation verifier, redaction + strict schema |
| `test_reviews.py` | 403 analyst, 404 other reviewer, reject → no outbox, idempotent replay, conflicting retry 409, stale 409, edit → redacted v2, 422 cases |
| `test_outbox_and_resume.py` | timeout + retry → exactly one ticket; tampered outbox payload blocked; interrupt survives a new graph/checkpointer instance and resumes on approval |

**CI** (`.github/workflows/ci.yml`, on every push / PR, no secrets needed):
backend (`pytest` + the free rules-only eval on Python 3.12), frontend (`npm ci`, typecheck,
production and mock builds on Node 22), and Docker (`docker compose build`, then the test suite
inside the built api image).

---

## Deployment

### Topology choice (assignment §4)

The assignment's **Path 1** is Google Cloud Run with OpenClaw or Hermes, monitored with Cloud
Logging / Monitoring, and with long-term state that survives instance replacement, restarts and
redeploys. CaseLens follows that shape, with one documented difference. The agent runtime is
**LangGraph inside the CaseLens service**, not an OpenClaw or Hermes agent. §4 allows alternative
topologies when they are technically justified, and LangGraph is justified here for three reasons:

- **The HITL feature depends on it.** It is built on LangGraph's durable `interrupt()` /
  `Command(resume)` and its checkpointer.
- **The fit is wrong for Hermes / OpenClaw.** Those are messaging-native personal-agent platforms.
  CaseLens is a review workflow with a web UI, a policy gate, and an agent that must hold *no*
  side-effecting tools.
- **The guardrails assume a closed tool set.** G2 / G4 / G7 / G9 rely on the agent having exactly
  three read-only, case-bound tools, and a general agent platform would widen that surface.

Why Cloud Run fits this problem:

- **Reviewer access.** A reviewer reaches the workspace over HTTPS with no local setup.
- **No credentials in images.** Secrets live in Secret Manager, and every service runs as its own
  keyless service account.
- **A real trust boundary.** The ticket sink is a separate private service. It accepts only the api
  service account (IAM `roles/run.invoker`) *and* the app-level bearer token.
- **Observability comes from the logs the app already writes.** Every trace event is a structured
  log line, so guardrail engagements, LLM calls, failures and deliveries become Cloud Monitoring
  metrics.

### Persistence on Cloud Run

Cloud Run's filesystem is in-memory and lost on every instance replacement, so it is never the
system of record:

| State | Store | Mechanism |
|---|---|---|
| Cases, evidence index, runs, trace, drafts, reviews, outbox, audit (`cases.db`) | Cloud Storage | Litestream restores on boot and streams WAL every 1 s (`deploy/cloudrun/entrypoint.sh`, `litestream.yml`) |
| LangGraph checkpoints, i.e. paused HITL runs (`checkpoints.db`) | Cloud Storage | same |
| Uploaded originals | Cloud Storage | Cloud Storage FUSE volume mounted at `/mnt/state` (`ORIGINALS_PATH`) |
| Ticket-sink receipts (`tickets.db`) | Cloud Storage | Litestream (`litestream-ticket-sink.yml`) |
| Secrets | Secret Manager | `--set-secrets` |

`caselens-api` runs with `--min-instances 1 --max-instances 1 --no-cpu-throttling`. SQLite has
one writer, and the run worker and outbox are background threads that must keep running between
requests. A local test of the same image showed the restore working: the container was replaced
and its disk wiped, and the pending review and its LangGraph checkpoint came back from the replica,
after which an edit resumed the graph.

**Limitations:**
- During a redeploy, Cloud Run briefly runs the old and new revisions together. Writes made to the
  old revision in that window (seconds) can be lost, so redeploy when no review is in progress.
- Litestream's replication lag on a hard crash is at most about 1 s.

### Deploy to Cloud Run

Prerequisites:
- the `gcloud` CLI, logged in (`gcloud auth login`);
- a project with billing or education credits;
- a filled-in `.env`. Its values are uploaded to Secret Manager; the file itself never leaves the
  machine, because `.gcloudignore` excludes it.

```powershell
powershell -ExecutionPolicy Bypass -File deploy\cloudrun\deploy.ps1 -Project <project-id> -Region us-west1
powershell -ExecutionPolicy Bypass -File deploy\cloudrun\monitoring.ps1 -Project <project-id> -Region us-west1 -Email <you@example.com>
```

`deploy.ps1` is idempotent. It enables the APIs, then creates:
- the Artifact Registry repo, the state bucket, two service accounts and six secrets;
- the images, built in Cloud Build;
- the private `caselens-ticket-sink` service and the public `caselens-api` service. The site is
  open (no login page); `-RequireLogin` turns the login back on, and `-RunsPerDay` sets the run cap.
  If Cloud Build is not permitted in your project, `-LocalBuild` builds with Docker and pushes. Use `-Private` if your organization blocks public services, then open the UI
  through `gcloud run services proxy caselens-api`.

`monitoring.ps1` adds:
- four log-based metrics: `caselens_guardrail_events`, `caselens_run_failures`, `caselens_llm_calls`
  and `caselens_tickets_delivered`;
- an uptime check on `/api/v1/health`;
- two alert policies;
- the **CaseLens** dashboard.

To prove persistence on Cloud Run:
1. Start a run and leave it at `awaiting_review`.
2. Force a new revision: `gcloud run services update caselens-api --region us-west1 --update-env-vars REDEPLOY=$(Get-Date -Format s)`.
3. Reload the run. It is still `awaiting_review` on the same draft version.
4. Approve it. The ticket is delivered once.

### Local deployment (Docker Compose)

`docker compose up -d` runs the same code as three containers, with SQLite on the `caselens_data`
named volume. It is used for development, the test suite, the eval and the adversarial runs. The
pending-review restart check for this mode is `scripts\verify_persistence.ps1`.

---

## Evaluation

Custom harness (`api/evals/`) on 37 labeled synthetic cases (`fixtures/cases/`, generated with
seed 599), comparing three modes on the same inputs: **rules-only**, **single-pass LLM**, and the
**iterative agent**. Each run uses a throwaway database. Each LLM mode is run 3×
(temperature 0, but a hosted model still varies, so variance is reported as mean ± sd).

Metrics: flag precision / recall / F1, key-finding recall, supported-claim rate (before and after
G5), gap correctness, self-correction trigger rate, retrieval iterations, latency p50/p95, tokens
and cost per case. At least three real prompt-injection attacks are run through the working app.

Results: [`EVALUATION_REPORT.md`](EVALUATION_REPORT.md) *(filled in after the eval run)*.

---

## Capability-to-Code Map

> Line ranges checked against the code on 2026-12-10. Re-check before submission.

| Category | Claimed Feature / Guardrail / Eval | Source File(s) & Line Numbers | Key Class / Function | Notes / Scope |
|---|---|---|---|---|
| Advanced Feature 1 | Multi-step planning with self-correction | `api/app/agent/nodes.py` (L139–165, L181–243), `api/app/agent/graph.py` (L31–36, L51–75), `api/app/policy/rules.py` (L27–45) | `plan()`, `assess()`, `route_next()`, `enforce_plan_floor()` | Model plans from a fixed catalog; a failed check triggers a `PlanRevision` (add/drop + reason, traced as `plan_revision`); the floor re-adds anything required |
| Advanced Feature 2 | Agentic RAG with iterative retrieval | `api/app/agent/retrieval_loop.py` (L26–82), `api/app/agent/tools.py` (L26–91), `api/app/retrieval/fts.py` (L58–93), `api/app/agent/nodes.py` (L246–290) | `run_retrieval()`, `make_tools()`, `search()`, `retrieve()` | Manual tool loop: search → judge → refine → `finish_retrieval(found\|gap)`; bounded by `MAX_RETRIEVAL_STEPS`; cited CA row re-validated in code |
| Advanced Feature 3 | Human-in-the-loop approval | `api/app/agent/nodes.py` (L396–403), `api/app/policy/gate.py` (L36–113), `api/app/worker.py` (L45–47, L59–108), `web/src/components/TicketReview.tsx` | `human_review()` (`interrupt`), `handle_review()`, `resume_with()`, `TicketReview` | LangGraph `interrupt()` / `Command(resume)`; edit → v+1; approve → outbox; reject → nothing sent; survives restart |
| Guardrail G1 | Upload validation | `api/app/guardrails/upload.py` (L51–70), `api/app/ingest/pdf.py` (L30–75), `api/app/ingest/csvfile.py` (L26–51), `api/app/ingest/eml.py` (L25–75) | `validate_upload()`, `parse_pdf()`, `parse_csv()`, `parse_eml()` | 413 / 415 / 422 before storage; PDFs with JS / launch / embedded files / encryption rejected |
| Guardrail G2 | Permission scoping (case-scoped tools) | `api/app/agent/tools.py` (L72–91), `api/app/retrieval/fts.py` (L41–55, L58–93), `api/app/auth.py` (L44–74) | `make_tools()`, `_scope_sql()`, `search()`, `require_case_access()` | No case id in tool schemas; SQL scope = bound case + run snapshot + reference; every call logged to `tool_access_log`; 404 not 403 |
| Guardrail G3 | Inert untrusted content | `api/app/guardrails/inert.py` (L49–116) | `html_to_text()`, `defang_links()`, `mask_account_numbers()`, `detect_instructions()`, `wrap_untrusted()` | Flags injection-like text as a `guardrail` trace event; no network/send tool exists |
| Guardrail G4 | Deterministic policy | `api/app/policy/rules.py` (L27–110), `api/app/agent/nodes.py` (L246–290, L307–329) | `enforce_plan_floor()`, `validate_approval_citations()`, `minimum_risk()`, `floor_risk()` | Bank change needs a CA row for vendor + new account + authorized role; vendor `notes` never read; risk can't be lowered by the model |
| Guardrail G5 | Output filtering (citation verifier) | `api/app/guardrails/citations.py` (L34–68), `api/app/agent/retrieval_loop.py` (L48–55) | `claim_supported()`, `verify_report()` | Value must appear in the cited, in-scope chunk; otherwise → unknowns (`unsupported_by_citation`) |
| Guardrail G6 | Ticket redaction | `api/app/guardrails/redact.py` (L23–50), `api/app/models.py` (`TicketPayload`) | `redact_ticket()`, `payload_sha256()` | Masks accounts and email local parts, removes URLs, `extra="forbid"` schema (no destination field); applied to reviewer edits too |
| Guardrail G7 | Approval policy gate + outbox | `api/app/policy/gate.py` (L36–113), `api/app/outbox.py` (L52–127), `ticket_sink/app.py` | `handle_review()`, `OutboxDispatcher.deliver_once()` | Authz, version binding, idempotency, one transaction, payload hash re-check, sink dedupe |
| Guardrail G8 | Rate limits + budgets | `api/app/guardrails/ratelimit.py` (L34–57), `api/app/agent/nodes.py` (L181–243), `api/app/agent/retrieval_loop.py` (L26–82) | `check_rate()`, `check_daily_runs()`, `assess()`, `run_retrieval()` | 429 on guest session / login / upload / run / review; `MAX_ITERATIONS`, `RUN_TIMEOUT_S`, `MAX_RETRIEVAL_STEPS` |
| Guardrail G9 | Capability isolation | `api/app/outbox.py`, `api/app/llm/nvidia_llm.py` (L97–169), `api/app/agent/tools.py`, `docker-compose.yml` | `OutboxDispatcher`, `NvidiaLLM` | Only `outbox.py` reads the ticket-sink token; the model's tools are read-only searches; ticket-sink is not published to the host |
| Adversarial Evals | ≥3 real prompt-injection tests | `api/evals/adversarial.py` (L83–165), `fixtures/adversarial/A1..A4/attack.json`, `artifacts/evals/adversarial_logs.json` | `main()` | Real HTTP runs on the live stack; records input, location, trace, outcome, tool access, ticket count before/after |
| Evaluation Harness | Custom harness, 3 modes × 37 cases × 2 repeats | `api/evals/run.py` (L33–114), `api/evals/baselines.py` (L43–96), `api/evals/metrics.py` (L23–89) | `main()`, `run_rules()`, `run_single_pass()`, `run_agent()`, `summarize()` | Precision/recall/F1, key-finding recall, supported-claim rate, gap correctness, self-correction rate, latency, tokens, cost |
| Deployment / Persistence | Cloud Run + Cloud Storage (Litestream, GCS FUSE) + Secret Manager + Cloud Logging/Monitoring; Docker Compose locally | `deploy/cloudrun/Dockerfile`, `deploy/cloudrun/entrypoint.sh`, `deploy/cloudrun/litestream.yml`, `deploy/cloudrun/deploy.ps1`, `deploy/cloudrun/monitoring.ps1`, `deploy/cloudrun/dashboard.json`, `api/app/observability.py`, `api/app/outbox.py` (L34–45 `_cloud_run_id_token`), `docker-compose.yml`, `api/app/worker.py` (L59–108) | `entrypoint.sh` (restore → `litestream replicate -exec`), `configure_logging()`, `RunWorker.resume_interrupted_runs()` | Pending review survives instance replacement / redeploy (state restored from GCS); compose: `scripts/verify_persistence.ps1` passes |
| CI | GitHub Actions | `.github/workflows/ci.yml` | — | pytest + rules eval, frontend typecheck/build, docker build + tests in image |

---

## Repository layout

```
.github/workflows/ci.yml   CI pipeline
api/            FastAPI app, LangGraph agent, guardrails, evals, tests (Python 3.12)
  app/          main.py config.py db.py schema.sql auth.py audit.py services.py worker.py outbox.py seed_demo.py
    routes/     auth, cases, evidence, runs, reviews, health
    ingest/     eml, pdf, csvfile, reference (VR/CA/POL), store, patterns
    retrieval/  fts.py (scoped SQLite FTS5)
    agent/      graph, nodes, state, prompts, tools, retrieval_loop, checks, report, trace
    llm/        base (protocol), nvidia_llm, anthropic_llm, fake (tests / offline), pricing
    policy/     rules (G4), gate (G7)
    guardrails/ upload (G1), inert (G3), citations (G5), redact (G6), ratelimit (G8)
  evals/        run.py (harness), baselines.py, metrics.py, adversarial.py
  tests/        59 tests, FakeLLM
web/            React + TypeScript + Vite + Tailwind UI (src/api/mock.ts = in-browser mock API)
ticket_sink/    test ticket service (dedupes by Idempotency-Key)
fixtures/       synthetic dataset: reference sources, labeled cases, adversarial inputs
scripts/        verify_persistence.ps1
deploy/cloudrun/ Cloud Run: Dockerfiles, Litestream config, entrypoint, cloudbuild.yaml,
                deploy.ps1, monitoring.ps1, alert policies, dashboard
EVALUATION_REPORT.md  deliverable 4
artifacts/      eval outputs (host-mounted)
AGENTS.md       guidance for coding agents
PROCESS_LOG.md  individual process log
```

---

## Scope and limitations

- **In scope:** synthetic fixtures; local web, API and test-ticket containers; a case database;
  exportable investigation reports.
- **Out of scope:** real payments, mailbox access, live link visits, attribution of criminal intent.
- One api process: rate limits are in-process token buckets and runs execute one at a time.
- G9 is enforced in code, not by a separate container: the ticket-sink token sits in the api
  container's environment, but only `outbox.py` reads it and the model has no tool that can.
- Lexical retrieval (FTS5/BM25) suits exact identifiers; it would miss paraphrased evidence.
- Fixture invoices are text PDFs; scanned (image-only) PDFs are rejected with 422.
- The hosted model is not deterministic even at temperature 0, so agent runs are not reproducible bit-for-bit.
- The free NIM tier is rate limited; a run takes one to two minutes.
- More limitations and failure modes: `EVALUATION_REPORT.md` §4.

---

## Deliverables

| # | Deliverable | Location |
|---|---|---|
| 1 | Source + README (this file) with capability map | repository |
| 2 | Demo video (5–10 min MP4) | Brightspace |
| 3 | Technical presentation (≥10 slides) | Brightspace (PDF export of the slide deck) |
| 4 | Evaluation report | `EVALUATION_REPORT.md` |
| 5 | Process log | `PROCESS_LOG.md` |

Frameworks and libraries are attributed by import. Code adapted from external sources carries a
`# Adapted from <URL> — <rationale>` comment and is listed in `PROCESS_LOG.md`.
