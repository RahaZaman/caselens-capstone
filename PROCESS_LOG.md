# PROCESS_LOG.md

## AI tools used

- **Claude Code (Harness / CLI)**
- **Cursor IDE**
- Models: **Opus 5.5**, **Sonnet 5.5**

## Development narrative

I built CaseLens solo from December 6 to 10, 2026: skeleton, web UI, backend and agent, tests, then
deployment. I chose to build three features in depth: self-correcting planning, iterative retrieval
and human approval. On the last day I made three changes. I switched from the paid Claude API to
NVIDIA NIM because it was simpler to set up; I replaced the login page with private per-browser
workspaces; and I moved hosting to Google Cloud Run in its own project, with state backed up to
Cloud Storage. [One sentence: why I picked invoice fraud.]

## AI-generated code attribution

Claude Code generated most of the code and documentation under my direction:

| Area | Files | My role |
|---|---|---|
| Backend, agent, guardrails | `api/app/**` | Chose the features and model; […] |
| Tests, eval harness | `api/tests/**`, `api/evals/**` | […] |
| Frontend | `web/src/**` | Asked for open access; […] |
| Fixtures, CI, deployment | `fixtures/`, `.github/`, `deploy/cloudrun/**` | Chose Cloud Run; […] |
| Docs, slides | `README.md`, `EVALUATION_REPORT.md`, slide deck | […] |

Adapted external code: none.

## Verification narrative

Claude Code ran 59 automated tests, four prompt-injection attacks and a 37-case evaluation against
the real model. On Cloud Run, a pending review survived a redeploy, and one approval created exactly
one ticket. The real model exposed a bug the tests had missed: clean invoices were escalated because
an unneeded approval check "failed". It was fixed and given a regression test.
[What I checked myself, e.g. the demo cases and their citations.]

## What I learned

This project allowed me to learn and revisit some common topics 
