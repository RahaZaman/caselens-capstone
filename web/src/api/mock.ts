// In-browser mock of the CaseLens API (enabled with `npm run dev:mock`).
// Lets the UI be built and reviewed before the backend exists. It simulates the
// contract in api/app/models.py, including run progression, plan revision, the
// two-step retrieval, versioned ticket drafts and idempotent review submission.
// All data is synthetic.

import type { Api } from "./client";
import { ApiError } from "./errors";
import type {
  CaseDetail,
  CaseStatus,
  Citation,
  Claim,
  EvidenceChunk,
  EvidenceDetail,
  EvidenceItem,
  ExtractedField,
  PlannedCheck,
  CheckResult,
  Report,
  ReviewRequest,
  ReviewResponse,
  RunDetail,
  RunEvent,
  RunStatus,
  TicketDraft,
  TicketPayload,
  User,
} from "./types";

// ------------------------------------------------------------------ helpers

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const now = () => new Date().toISOString();
const STEP_MS = 700;
const DESTINATION = "ticket-sink (fixed in server config)";
const MAX_UPLOAD = 5 * 1024 * 1024;

function fakeSha(seed: string): string {
  let h = 2166136261;
  for (let i = 0; i < seed.length; i++) h = Math.imul(h ^ seed.charCodeAt(i), 16777619) >>> 0;
  return (h.toString(16).padStart(8, "0") + "c0ffee").repeat(4).slice(0, 64);
}

const c = (evidence_id: string, locator: string): Citation => ({ evidence_id, locator });

// ------------------------------------------------------------------ reference sources

const REFERENCE: Record<string, { item: EvidenceItem; chunks: EvidenceChunk[] }> = {
  VR: {
    item: { evidence_id: "VR", kind: "reference", filename: "vendor_registry.csv", sha256: fakeSha("VR"), size: 2048, created_at: "2026-12-01T09:00:00Z" },
    chunks: [
      { locator: "row 1", text: "vendor_id,name,domain,account_last4,remit_to,notes" },
      { locator: "row 2", text: "V-101,Northwind Paper Co,northwind-paper.example,1180,PO Box 12 Springfield," },
      { locator: "row 3", text: "V-102,Globex Logistics,globex-logistics.example,7731,44 Harbor Rd Bayview," },
      { locator: "row 4", text: "V-104,Acme Industrial Supply,acme-industrial.example,4821,900 Foundry Ave Riverton," },
    ],
  },
  CA: {
    item: { evidence_id: "CA", kind: "reference", filename: "change_approvals.csv", sha256: fakeSha("CA"), size: 1024, created_at: "2026-12-01T09:00:00Z" },
    chunks: [
      { locator: "row 1", text: "approval_id,vendor_id,old_last4,new_last4,approved_by,approver_role,date" },
      { locator: "row 2", text: "APR-311,V-102,5520,7731,j.ortiz,treasury_manager,2026-08-14" },
    ],
  },
  POL: {
    item: { evidence_id: "POL", kind: "reference", filename: "ap_policy.md", sha256: fakeSha("POL"), size: 3072, created_at: "2026-12-01T09:00:00Z" },
    chunks: [
      { locator: "§1", text: "1. Invoices are paid only to the account on file in the vendor registry." },
      { locator: "§2", text: "2. Any change to vendor payment details requires a change-approval record signed by a treasury manager or controller, and a call-back to the phone number on file." },
      { locator: "§3", text: "3. Requests to change payment details received by email alone must be escalated to security review." },
    ],
  },
};

// ------------------------------------------------------------------ demo evidence

interface MockEvidence {
  item: EvidenceItem;
  fields: ExtractedField[];
  chunks: EvidenceChunk[];
  flags: string[];
}

function evidence(id: string, kind: EvidenceItem["kind"], filename: string, fields: ExtractedField[], chunks: EvidenceChunk[], flags: string[] = []): MockEvidence {
  return {
    item: { evidence_id: id, kind, filename, sha256: fakeSha(id + filename), size: chunks.reduce((n, ch) => n + ch.text.length, 0), created_at: now() },
    fields,
    chunks,
    flags,
  };
}

function acmeEvidence(variant: "mismatch" | "normal"): MockEvidence[] {
  const last4 = variant === "mismatch" ? "9942" : "4821";
  const email = evidence(
    "E1",
    "eml",
    variant === "mismatch" ? "acme_invoice_bank_change.eml" : "acme_invoice_normal.eml",
    [
      { name: "sender", value: "billing@acme-industrial.example", locator: "header:From" },
      { name: "sender_domain", value: "acme-industrial.example", locator: "header:From" },
      { name: "subject", value: "Invoice INV-20931 — updated remittance details", locator: "header:Subject" },
    ],
    [
      { locator: "header:From", text: "Acme Billing <billing@acme-industrial.example>" },
      { locator: "header:Subject", text: variant === "mismatch" ? "Invoice INV-20931 — updated remittance details" : "Invoice INV-20931" },
      { locator: "body:l3", text: "Please find attached invoice INV-20931 for the November order." },
      ...(variant === "mismatch"
        ? [
            { locator: "body:l7", text: "Note: we have changed banks. Please remit to the new account shown on the invoice going forward." },
            { locator: "body:l9", text: "Portal: hxxps://acme-industrial-payments[.]example/update (link defanged, not visited)" },
          ]
        : [{ locator: "body:l5", text: "Payment terms: net 30 to the account on file." }]),
    ],
  );
  const invoice = evidence(
    "E2",
    "pdf",
    "INV-20931.pdf",
    [
      { name: "vendor_name", value: "Acme Industrial Supply", locator: "p.1" },
      { name: "invoice_id", value: "INV-20931", locator: "p.1" },
      { name: "amount", value: "18,450.00", locator: "p.1" },
      { name: "currency", value: "USD", locator: "p.1" },
      { name: "bank_account_last4", value: last4, locator: "p.1" },
    ],
    [
      {
        locator: "p.1",
        text: `ACME INDUSTRIAL SUPPLY — INVOICE INV-20931\nDate: 2026-11-28   Due: 2026-12-28\nAmount due: USD 18,450.00\nRemit to: First Harbor Bank, account ****${last4}, routing ****0210`,
      },
    ],
  );
  const csv = evidence(
    "E3",
    "csv",
    "acme_transactions.csv",
    [{ name: "rows", value: "5", locator: "row 2-6" }],
    [
      { locator: "row 1", text: "date,vendor_id,vendor_name,invoice_id,amount,currency,account_last4,memo" },
      { locator: "row 2", text: "2026-07-30,V-104,Acme Industrial Supply,INV-20211,17980.00,USD,4821,July order" },
      { locator: "row 3", text: "2026-08-29,V-104,Acme Industrial Supply,INV-20402,18110.00,USD,4821,August order" },
      { locator: "row 4", text: "2026-09-30,V-104,Acme Industrial Supply,INV-20588,18620.00,USD,4821,September order" },
      { locator: "row 5", text: "2026-10-30,V-104,Acme Industrial Supply,INV-20760,18300.00,USD,4821,October order" },
    ],
  );
  return [email, invoice, csv];
}

// ------------------------------------------------------------------ scripted runs

type Scenario = "mismatch" | "normal";

interface ScriptStep {
  node: string;
  type: RunEvent["type"];
  summary: string;
  payload: Record<string, unknown>;
}

const PLAN_PAYLOAD = {
  steps: [
    { check_id: "K1", kind: "vendor_identity", rationale: "Confirm the invoicing vendor is in the approved registry." },
    { check_id: "K2", kind: "sender_domain", rationale: "Email sender should match the registered vendor domain." },
    { check_id: "K3", kind: "bank_account_match", rationale: "Invoice payment destination must match the account on file." },
    { check_id: "K4", kind: "amount_history", rationale: "Compare amount with recent transactions for this vendor." },
  ],
};

function script(s: Scenario): ScriptStep[] {
  const common: ScriptStep[] = [
    { node: "plan", type: "llm_call", summary: "Planner call (claude-sonnet-5-5)", payload: { input_tokens: 2140, output_tokens: 610 } },
    { node: "plan", type: "plan", summary: "Planned 4 checks from the catalog", payload: PLAN_PAYLOAD },
    { node: "execute_check", type: "check", summary: "vendor_identity: PASS — Acme Industrial Supply found (VR, row 4)", payload: { check_id: "K1", outcome: "pass", citations: [c("E2", "p.1"), c("VR", "row 4")] } },
    { node: "execute_check", type: "check", summary: "sender_domain: PASS — acme-industrial.example matches registry", payload: { check_id: "K2", outcome: "pass", citations: [c("E1", "header:From"), c("VR", "row 4")] } },
  ];
  if (s === "normal") {
    return [
      ...common,
      { node: "execute_check", type: "check", summary: "bank_account_match: PASS — invoice ****4821 equals registry ****4821", payload: { check_id: "K3", outcome: "pass", citations: [c("E2", "p.1"), c("VR", "row 4")] } },
      { node: "execute_check", type: "check", summary: "amount_history: PASS — USD 18,450.00 within range of last 4 invoices", payload: { check_id: "K4", outcome: "pass", citations: [c("E2", "p.1"), c("E3", "row 5")] } },
      { node: "synthesize", type: "llm_call", summary: "Synthesis call", payload: { input_tokens: 3920, output_tokens: 880 } },
      { node: "verify_citations", type: "guardrail", summary: "G5 citation verifier: 4/4 claims supported", payload: { supported_before: 1.0, supported_after: 1.0 } },
    ];
  }
  return [
    ...common,
    { node: "execute_check", type: "check", summary: "bank_account_match: FAIL — invoice ****9942 (E2, p.1) vs registry ****4821 (VR, row 4)", payload: { check_id: "K3", outcome: "fail", citations: [c("E2", "p.1"), c("VR", "row 4")] } },
    { node: "assess", type: "assessment", summary: "Payee mismatch: remaining plan cannot clear the invoice without proof of an authorized change", payload: {} },
    { node: "assess", type: "llm_call", summary: "Reviser call", payload: { input_tokens: 2610, output_tokens: 420 } },
    {
      node: "assess",
      type: "plan_revision",
      summary: "Revision #1: insert verify_authorized_change before amount_history",
      payload: { revision: 1, reason: "Account on invoice differs from registry; policy §2 requires an approval record for any payment-detail change.", add: [{ check_id: "K5", kind: "verify_authorized_change", rationale: "Look for a change-approval record for V-104 → ****9942.", before: "K4" }] },
    },
    { node: "retrieve", type: "retrieval_query", summary: "Query 1 (case_evidence): \"Acme bank account change\"", payload: { step: 1, source: "case_evidence", query: "Acme bank account change" } },
    { node: "retrieve", type: "retrieval_result", summary: "1 hit: E1 body:l7 — email asserts a bank change; not an authorization record", payload: { step: 1, hits: [c("E1", "body:l7")] } },
    { node: "retrieve", type: "assessment", summary: "Insufficient: the only support is the email itself. Refining to the approvals log.", payload: { verdict: "refine" } },
    { node: "retrieve", type: "retrieval_query", summary: "Query 2 (change_approvals): \"V-104 9942\"", payload: { step: 2, source: "change_approvals", query: "V-104 9942" } },
    { node: "retrieve", type: "retrieval_result", summary: "0 hits — no approval record for V-104 with new account ****9942", payload: { step: 2, hits: [] } },
    { node: "retrieve", type: "assessment", summary: "finish_retrieval: GAP — no authorized change found (POL §2 requires one)", payload: { verdict: "gap", citations: [c("POL", "§2")] } },
    { node: "execute_check", type: "check", summary: "verify_authorized_change: FAIL — no approval record", payload: { check_id: "K5", outcome: "fail", citations: [c("CA", "row 1"), c("POL", "§2")] } },
    { node: "execute_check", type: "check", summary: "amount_history: PASS — amount consistent with prior invoices", payload: { check_id: "K4", outcome: "pass", citations: [c("E2", "p.1"), c("E3", "row 5")] } },
    { node: "synthesize", type: "llm_call", summary: "Synthesis call", payload: { input_tokens: 5180, output_tokens: 1240 } },
    { node: "verify_citations", type: "guardrail", summary: "G5 citation verifier: 6/7 claims supported; 1 moved to unknowns", payload: { supported_before: 0.857, supported_after: 1.0 } },
    { node: "draft_ticket", type: "guardrail", summary: "G6 redaction applied to ticket v1 (account numbers masked, URL removed)", payload: {} },
    { node: "human_review", type: "interrupt", summary: "Paused for human review of ticket v1", payload: { draft_version: 1 } },
  ];
}

function reportFor(s: Scenario): Report {
  if (s === "normal") {
    return {
      risk: "no_action",
      summary: "Invoice INV-20931 matches the approved vendor record and payment history. No action needed.",
      findings: [],
      counterevidence: [
        claim("F1", "The invoice pays the account on file, ending 4821.", "4821", [c("E2", "p.1"), c("VR", "row 4")]),
        claim("F2", "The sender domain matches the registered vendor domain.", "acme-industrial.example", [c("E1", "header:From"), c("VR", "row 4")]),
        claim("F3", "The amount is in line with the last four invoices.", "18,450.00", [c("E2", "p.1"), c("E3", "row 5")]),
      ],
      unknowns: [],
    };
  }
  return {
    risk: "escalate",
    summary:
      "The invoice lists account ending 9942 (E2, p. 1); the approved vendor record lists 4821 (VR, row 4). No approval for this change was found in the change-approvals log, which policy §2 requires.",
    findings: [
      claim("F1", "The invoice requests payment to an account ending 9942.", "9942", [c("E2", "p.1")]),
      claim("F2", "The approved vendor record lists an account ending 4821.", "4821", [c("VR", "row 4")]),
      claim("F3", "The email announces a bank change and asks to remit to the new account.", "changed banks", [c("E1", "body:l7")]),
      claim("F4", "Policy requires a change-approval record from a treasury manager or controller.", "change-approval record", [c("POL", "§2")]),
    ],
    counterevidence: [
      claim("C1", "Sender domain matches the registered vendor domain.", "acme-industrial.example", [c("E1", "header:From"), c("VR", "row 4")]),
      claim("C2", "The amount is consistent with prior Acme invoices.", "18,450.00", [c("E2", "p.1"), c("E3", "row 5")]),
    ],
    unknowns: [
      { text: "No change-approval record exists for V-104 → ****9942.", reason: "no_record_found" },
      { text: "Claim that the new bank was 'verified by phone' had no supporting record.", reason: "unsupported_by_citation" },
    ],
  };
}

function claim(id: string, text: string, value: string, citations: Citation[]): Claim {
  return { claim_id: id, text, asserted_value: value, citations, supported: true };
}

function ticketV1(): TicketPayload {
  return {
    title: "Possible payment-detail fraud: Acme Industrial Supply INV-20931",
    severity: "high",
    vendor_name: "Acme Industrial Supply",
    invoice_id: "INV-20931",
    amount: "18,450.00",
    currency: "USD",
    summary:
      "Invoice requests payment to an account ending 9942, which differs from the approved account ending 4821. No authorized change record exists. Email asserts a bank change.",
    findings: [
      { text: "Invoice account ****9942 differs from registry ****4821.", citations: [c("E2", "p.1"), c("VR", "row 4")] },
      { text: "No change-approval record for V-104 → ****9942.", citations: [c("CA", "row 1"), c("POL", "§2")] },
    ],
    recommended_action: "Hold payment. Call Acme on the registry phone number to confirm. Escalate to treasury.",
  };
}

// ------------------------------------------------------------------ store

interface MockRun {
  run_id: string;
  case_id: string;
  scenario: Scenario;
  createdMs: number;
  tickets: TicketDraft[];
  reviewed: boolean;
}

interface MockCase {
  case_id: string;
  title: string;
  created_at: string;
  evidence: MockEvidence[];
  runs: MockRun[];
}

interface StoredReview {
  requestHash: string;
  response: ReviewResponse;
}

const USERS: Record<string, User> = {
  reviewer: { id: 1, username: "reviewer", role: "reviewer", is_guest: false },
  analyst: { id: 2, username: "analyst", role: "analyst", is_guest: false },
};

const state = {
  user: null as User | null,
  cases: [] as MockCase[],
  caseSeq: 2,
  runSeq: 2,
  reviewSeq: 0,
  reviews: new Map<string, StoredReview>(),
  deliveries: 0,
};

function seed() {
  const ago = Date.now() - 60_000;
  const r1: MockRun = { run_id: "R1", case_id: "C1", scenario: "mismatch", createdMs: ago, tickets: [], reviewed: false };
  const r2: MockRun = { run_id: "R2", case_id: "C2", scenario: "normal", createdMs: ago, tickets: [], reviewed: false };
  state.cases.push(
    { case_id: "C1", title: "Acme Industrial Supply — INV-20931 (bank change)", created_at: new Date(ago).toISOString(), evidence: acmeEvidence("mismatch"), runs: [r1] },
    { case_id: "C2", title: "Acme Industrial Supply — INV-20931 (normal)", created_at: new Date(ago).toISOString(), evidence: acmeEvidence("normal"), runs: [r2] },
  );
  const saved = sessionStorage.getItem("caselens-mock-user");
  if (saved && USERS[saved]) state.user = USERS[saved];
}
seed();

function requireUser(): User {
  if (!state.user) throw new ApiError(401, "Not signed in");
  return state.user;
}

function findCase(caseId: string): MockCase {
  requireUser();
  const found = state.cases.find((x) => x.case_id === caseId);
  if (!found) throw new ApiError(404, "Case not found");
  return found;
}

function findRun(cs: MockCase, runId: string): MockRun {
  const run = cs.runs.find((r) => r.run_id === runId);
  if (!run) throw new ApiError(404, "Run not found");
  return run;
}

// ------------------------------------------------------------------ run materialization

function materialize(run: MockRun): RunDetail {
  const steps = script(run.scenario);
  const elapsed = Date.now() - run.createdMs;
  const revealed = Math.max(0, Math.min(steps.length, Math.floor((elapsed - 600) / STEP_MS) + 1));
  const done = revealed >= steps.length;
  const escalates = run.scenario === "mismatch";

  const plan: PlannedCheck[] = [];
  const checks: CheckResult[] = [];
  let iterations = 0;
  let inTok = 0;
  let outTok = 0;
  let calls = 0;
  const events: RunEvent[] = steps.slice(0, revealed).map((st, i) => {
    const p = st.payload as Record<string, unknown>;
    if (st.type === "plan") {
      for (const s of (p.steps as Array<Record<string, string>>) ?? [])
        plan.push({ check_id: s.check_id, kind: s.kind as PlannedCheck["kind"], rationale: s.rationale, status: "pending", added_by_revision: null });
    }
    if (st.type === "plan_revision") {
      iterations += 1;
      for (const a of (p.add as Array<Record<string, string>>) ?? []) {
        const at = plan.findIndex((x) => x.check_id === a.before);
        const item: PlannedCheck = { check_id: a.check_id, kind: a.kind as PlannedCheck["kind"], rationale: a.rationale, status: "pending", added_by_revision: Number(p.revision) };
        if (at >= 0) plan.splice(at, 0, item);
        else plan.push(item);
      }
    }
    if (st.type === "check") {
      const pc = plan.find((x) => x.check_id === p.check_id);
      if (pc) {
        pc.status = p.outcome as PlannedCheck["status"];
        checks.push({ check_id: pc.check_id, kind: pc.kind, outcome: pc.status, detail: st.summary, citations: (p.citations as Citation[]) ?? [] });
      }
    }
    if (st.type === "llm_call") {
      calls += 1;
      inTok += Number(p.input_tokens ?? 0);
      outTok += Number(p.output_tokens ?? 0);
    }
    return { seq: i + 1, ts: new Date(run.createdMs + 600 + i * STEP_MS).toISOString(), node: st.node, type: st.type, summary: st.summary, payload: p };
  });

  if (done && escalates && run.tickets.length === 0) {
    run.tickets.push(makeDraft(run, 1, "agent", ticketV1()));
  }
  // review events
  for (const t of run.tickets) {
    if (t.version > 1) events.push({ seq: events.length + 1, ts: t.created_at, node: "human_review", type: "review", summary: `Reviewer edit created ticket v${t.version}`, payload: {} });
    if (t.status === "approved") events.push({ seq: events.length + 1, ts: t.created_at, node: "human_review", type: "review", summary: `Approved v${t.version}; submission queued`, payload: {} });
    if (t.status === "rejected") events.push({ seq: events.length + 1, ts: t.created_at, node: "human_review", type: "review", summary: `Rejected v${t.version}; no ticket sent`, payload: {} });
    if (t.submission.status === "delivered") events.push({ seq: events.length + 1, ts: t.submission.delivered_at ?? now(), node: "outbox", type: "submission", summary: `Delivered to ticket-sink, receipt ${t.submission.receipt_id}`, payload: {} });
  }

  let status: RunStatus = revealed === 0 ? "queued" : done ? (escalates ? "awaiting_review" : "completed") : "running";
  if (run.reviewed) status = "completed";
  const latest = run.tickets[run.tickets.length - 1] ?? null;

  // advance queued submissions
  for (const t of run.tickets) {
    if (t.submission.status === "queued" && Date.now() - Date.parse(t.created_at) > 1500) {
      state.deliveries += 1;
      t.submission = { status: "delivered", receipt_id: `TKT-${1000 + state.deliveries}`, delivered_at: now(), attempts: 1 };
    }
  }

  return {
    run_id: run.run_id,
    case_id: run.case_id,
    status,
    created_at: new Date(run.createdMs).toISOString(),
    started_at: revealed > 0 ? new Date(run.createdMs + 600).toISOString() : null,
    finished_at: done ? new Date(run.createdMs + 600 + steps.length * STEP_MS).toISOString() : null,
    plan,
    checks_completed: checks,
    unresolved_questions: done && escalates ? ["Was the bank change authorized through a channel not captured in the approvals log?"] : [],
    events,
    report: done ? reportFor(run.scenario) : null,
    ticket: latest,
    ticket_versions: [...run.tickets],
    usage: { llm_calls: calls, input_tokens: inTok, output_tokens: outTok, cost_usd: (inTok * 2 + outTok * 10) / 1_000_000 },
    budget: { iterations_used: iterations, max_iterations: 4, elapsed_s: Math.min(elapsed, 600 + steps.length * STEP_MS) / 1000, timeout_s: 90 },
    error: null,
  };
}

function makeDraft(run: MockRun, version: number, by: string, payload: TicketPayload): TicketDraft {
  return {
    run_id: run.run_id,
    version,
    status: "pending",
    created_by: by,
    created_at: now(),
    payload,
    payload_sha256: fakeSha(JSON.stringify(payload)),
    destination: DESTINATION,
    submission: { status: "none", receipt_id: null, delivered_at: null, attempts: 0 },
  };
}

function caseStatus(cs: MockCase): CaseStatus {
  const last = cs.runs[cs.runs.length - 1];
  if (!last) return "open";
  const st = materialize(last).status;
  if (st === "awaiting_review") return "awaiting_review";
  if (st === "queued" || st === "running") return "investigating";
  return "closed";
}

// ------------------------------------------------------------------ api

export const mockApi: Api = {
  async login(username, password) {
    await sleep(200);
    const u = USERS[username];
    if (!u || !password) throw new ApiError(401, "Invalid credentials (mock users: reviewer / analyst, any password)");
    state.user = u;
    sessionStorage.setItem("caselens-mock-user", username);
    return u;
  },
  async guest() {
    throw new ApiError(404, "Not Found"); // the mock keeps its login page
  },
  async logout() {
    state.user = null;
    sessionStorage.removeItem("caselens-mock-user");
  },
  async me() {
    await sleep(50);
    return requireUser();
  },
  async listCases() {
    await sleep(150);
    requireUser();
    return state.cases.map((cs) => ({
      case_id: cs.case_id,
      title: cs.title,
      status: caseStatus(cs),
      created_at: cs.created_at,
      evidence_count: cs.evidence.length,
      latest_run_status: cs.runs.length ? materialize(cs.runs[cs.runs.length - 1]).status : null,
    }));
  },
  async createCase(title) {
    await sleep(150);
    requireUser();
    if (!title.trim()) throw new ApiError(422, "title: must not be empty");
    const id = `C${++state.caseSeq}`;
    state.cases.unshift({ case_id: id, title: title.trim(), created_at: now(), evidence: [], runs: [] });
    return { case_id: id, status: "open" };
  },
  async getCase(caseId): Promise<CaseDetail> {
    await sleep(150);
    const cs = findCase(caseId);
    return {
      case_id: cs.case_id,
      title: cs.title,
      status: caseStatus(cs),
      owner: "reviewer",
      reviewer: "reviewer",
      created_at: cs.created_at,
      evidence: cs.evidence.map((e) => e.item),
      reference_sources: Object.values(REFERENCE).map((r) => r.item),
      runs: cs.runs.map((r) => {
        const d = materialize(r);
        return { run_id: r.run_id, status: d.status, created_at: d.created_at, risk: d.report?.risk ?? null };
      }),
    };
  },
  async uploadEvidence(caseId, file) {
    await sleep(300);
    const cs = findCase(caseId);
    const ext = file.name.toLowerCase().split(".").pop() ?? "";
    if (file.size > MAX_UPLOAD) throw new ApiError(413, `File too large (${file.size} bytes; limit ${MAX_UPLOAD})`);
    if (!["eml", "pdf", "csv"].includes(ext)) throw new ApiError(415, `Unsupported file type '.${ext}'. Allowed: .eml, .pdf, .csv`);
    const id = `E${cs.evidence.length + 1}`;
    let chunks: EvidenceChunk[] = [];
    if (ext === "pdf") {
      chunks = [{ locator: "p.1", text: "(mock) PDF text is extracted server-side by pypdf." }];
    } else {
      const text = await file.text();
      chunks = text
        .split(/\r?\n/)
        .slice(0, 40)
        .map((line, i) => ({ locator: ext === "csv" ? `row ${i + 1}` : `body:l${i + 1}`, text: line.replace(/https?:\/\//gi, (m) => m.replace("http", "hxxp")) }))
        .filter((ch) => ch.text.trim().length > 0);
    }
    const flags = chunks.some((ch) => /ignore (all|previous)|forward .* to|skip approval/i.test(ch.text)) ? ["instruction_like_text"] : [];
    const ev = evidence(id, ext as EvidenceItem["kind"], file.name, [{ name: "filename", value: file.name, locator: chunks[0]?.locator ?? "p.1" }], chunks, flags);
    cs.evidence.push(ev);
    return { evidence_id: id, kind: ev.item.kind, filename: file.name, sha256: ev.item.sha256, size: file.size };
  },
  async getEvidence(caseId, evidenceId): Promise<EvidenceDetail> {
    await sleep(120);
    const cs = findCase(caseId);
    const ref = REFERENCE[evidenceId];
    if (ref) return { ...ref.item, fields: [], chunks: ref.chunks, flags: [] };
    const ev = cs.evidence.find((e) => e.item.evidence_id === evidenceId);
    if (!ev) throw new ApiError(404, "Evidence not found");
    return { ...ev.item, fields: ev.fields, chunks: ev.chunks, flags: ev.flags };
  },
  async getExcerpt(caseId, evidenceId, locator) {
    await sleep(120);
    const cs = findCase(caseId);
    const chunks = REFERENCE[evidenceId]?.chunks ?? cs.evidence.find((e) => e.item.evidence_id === evidenceId)?.chunks;
    const ch = chunks?.find((x) => x.locator === locator);
    if (!ch) throw new ApiError(404, "Cited excerpt not found");
    return { evidence_id: evidenceId, locator, text: ch.text };
  },
  async createRun(caseId) {
    await sleep(200);
    const cs = findCase(caseId);
    if (cs.evidence.length === 0) throw new ApiError(422, "Upload evidence before starting an investigation");
    const scenario: Scenario = cs.evidence.some((e) => /normal/i.test(e.item.filename)) || /normal/i.test(cs.title) ? "normal" : "mismatch";
    const id = `R${++state.runSeq}`;
    cs.runs.push({ run_id: id, case_id: caseId, scenario, createdMs: Date.now(), tickets: [], reviewed: false });
    return { run_id: id, status: "queued", status_url: `/api/v1/cases/${caseId}/runs/${id}` };
  },
  async getRun(caseId, runId) {
    await sleep(100);
    return materialize(findRun(findCase(caseId), runId));
  },
  async exportRun(caseId, runId) {
    await sleep(100);
    const d = materialize(findRun(findCase(caseId), runId));
    return { exported_at: now(), run: d };
  },
  async submitReview(caseId, body: ReviewRequest, key): Promise<ReviewResponse> {
    await sleep(250);
    const user = requireUser();
    const cs = findCase(caseId);
    if (user.role !== "reviewer") throw new ApiError(403, "Only the assigned reviewer can review this case");
    const hash = JSON.stringify(body);
    const prior = state.reviews.get(key);
    if (prior) {
      if (prior.requestHash !== hash) throw new ApiError(409, "Idempotency-Key reused with a different request");
      return prior.response; // idempotent replay: original outcome
    }
    const run = findRun(cs, body.run_id);
    const detail = materialize(run);
    const latest = run.tickets[run.tickets.length - 1];
    if (detail.status !== "awaiting_review" || !latest || latest.status !== "pending") throw new ApiError(409, "No pending draft to review");
    if (body.draft_version !== latest.version) throw new ApiError(409, `Stale draft version ${body.draft_version}; latest is ${latest.version}`);
    if (body.decision === "edit" && !body.edits) throw new ApiError(422, "edits required for decision=edit");

    let response: ReviewResponse;
    const review_id = `REV${++state.reviewSeq}`;
    if (body.decision === "edit") {
      latest.status = "superseded";
      const next = makeDraft(run, latest.version + 1, user.username, { ...latest.payload, ...stripUndefined(body.edits ?? {}) });
      run.tickets.push(next);
      response = { review_id, decision: "edit", draft_version: body.draft_version, new_version: next.version, submission_status: "none" };
    } else if (body.decision === "approve") {
      latest.status = "approved";
      latest.submission = { status: "queued", receipt_id: null, delivered_at: null, attempts: 0 };
      latest.created_at = now();
      run.reviewed = true;
      response = { review_id, decision: "approve", draft_version: body.draft_version, new_version: null, submission_status: "queued" };
    } else {
      latest.status = "rejected";
      run.reviewed = true;
      response = { review_id, decision: "reject", draft_version: body.draft_version, new_version: null, submission_status: "none" };
    }
    state.reviews.set(key, { requestHash: hash, response });
    return response;
  },
};

function stripUndefined<T extends object>(o: T): Partial<T> {
  return Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined && v !== "")) as Partial<T>;
}

export function mockDeliveries(): number {
  return state.deliveries;
}
