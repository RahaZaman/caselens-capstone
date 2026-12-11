# AGENTS.md — CaseLens

Guidance for any coding agent (Claude Code, Codex, Cursor, …) working in this repository.

## What this is

CaseLens is the CSCI 599 Assignment 4 capstone: a local review workspace for suspicious
invoice emails. A reviewer uploads a synthetic `.eml`, a text-based invoice PDF and an optional
transactions CSV. A LangGraph agent plans checks against approved vendor records, revises its
plan when a check fails, retrieves targeted evidence iteratively, and writes a report in which
every claim cites `(evidence_id, locator)`. A human approves, edits or rejects a redacted ticket;
only an approved version is delivered to the test ticket service.

## Claimed advanced features (exactly these three)

1. **Multi-step planning with self-correction** — `api/app/agent/` (`plan`, `assess` nodes).
2. **Agentic RAG with iterative retrieval** — `api/app/agent/retrieval_loop.py`, `api/app/retrieval/fts.py`.
3. **Human-in-the-loop approval** — LangGraph `interrupt()` / `Command(resume=...)` in
   `api/app/agent/nodes.py::human_review`, API gate in `api/app/policy/gate.py`, web form in
   `web/src/components/TicketReview.tsx`.

A 4th feature (long-term vendor memory) is a stretch goal only after the Day-3 checkpoint.

## Hard rules (grading caps depend on these)

- **Guardrails are code, never prompt text.** Every guardrail G1–G9 (see README) must be
  enforceable in code or architecture. A system-prompt instruction alone does not count.
- **The LLM never holds side-effecting capability.** No network, email or ticket tools; no
  ticket-sink token in the agent process path. Only `api/app/outbox.py` talks to ticket-sink.
- **Case-scoped tools.** Tools are closures bound to `case_id` + run snapshot. Never add a
  `case_id` (or similar scope) parameter to a model-facing tool schema.
- **Ticket destination is server config**, never part of a model- or reviewer-editable payload.
- **Policy floors live in `api/app/policy/rules.py`.** e.g. a failed `bank_account_match` always
  forces `verify_authorized_change`; vendor `notes` fields are never treated as policy.
- **Untrusted text stays inert.** Evidence is rendered as text (no `dangerouslySetInnerHTML`),
  links are defanged, and nothing ever fetches a URL found in evidence.
- **Adversarial tests must be real runs** through the working app (`api/evals/adversarial.py`),
  with traces saved — never simulated. `LLM_PROVIDER=offline` (FakeLLM) is for tests/CI/UI dry
  runs only; never report its output as a result.

## Conventions

- IDs: cases `C<n>`, runs `R<n>`, case evidence `E<n>`; reference sources `VR` (vendor
  registry), `CA` (change approvals), `POL` (AP policy).
- Locators: `p.<n>` (PDF page), `row <n>` (CSV/reference row), `header:<Name>` / `body:l<n>`
  (email), `§<n>` (policy section).
- API base path `/api/v1`. Errors: 403 unauthorized review, 404 inaccessible case/evidence
  (never 403 — don't leak existence), 409 stale version or conflicting idempotent retry, 413
  oversized upload, 415 unsupported type, 422 invalid fields, 429 rate limited. Validate before
  any side effect.
- Frontend types in `web/src/api/types.ts` mirror `api/app/models.py`. Change both together.
- Code adapted from docs, tutorials or repos gets `# Adapted from <URL> — <one-line rationale>`
  (academic-integrity requirement) and is listed in `PROCESS_LOG.md`.

## Commands

```bash
docker compose build
docker compose up -d                                   # UI at http://localhost:8080 (api seeds on startup)
docker compose run --rm api pytest -q
docker compose run --rm api python -m evals.run
docker compose run --rm api python -m evals.adversarial # stack running + a real LLM_PROVIDER
docker compose run --rm api python -m evals.run --modes rules   # free, no LLM
cd web && npm run dev:mock                             # UI only, in-browser mock API
```

## Course documents

The assignment PDFs (`Assignment_4_Description.pdf`, `Lecture_27_capstone_discussion.pdf`,
`CaseLens_Project_Overview.pdf`) live in the owner's Downloads folder. Their requirements are
already distilled into `README.md` and `EVALUATION_REPORT.md`. Do not re-read them whole; read a single page
only when a specific requirement must be checked.

## Keep in sync

- README "Capability-to-Code Map": update file paths, line ranges and function names whenever
  the code they point at moves. TAs grade from it.
- `EVALUATION_REPORT.md`: numbers only from `artifacts/evals/` outputs, never estimates
  presented as measurements.
