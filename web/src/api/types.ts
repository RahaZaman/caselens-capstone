// Mirrors api/app/models.py — change both together.

export type Role = "reviewer" | "analyst";
export type CaseStatus = "open" | "investigating" | "awaiting_review" | "closed";
export type EvidenceKind = "eml" | "pdf" | "csv" | "reference";
export type RunStatus = "queued" | "running" | "awaiting_review" | "completed" | "failed";
export type CheckKind =
  | "vendor_identity"
  | "sender_domain"
  | "bank_account_match"
  | "amount_history"
  | "duplicate_invoice"
  | "verify_authorized_change";
export type CheckOutcome = "pending" | "pass" | "fail" | "inconclusive" | "skipped";
export type Risk = "escalate" | "no_action" | "insufficient_evidence";
export type EventType =
  | "plan"
  | "plan_revision"
  | "check"
  | "retrieval_query"
  | "retrieval_result"
  | "assessment"
  | "guardrail"
  | "llm_call"
  | "budget"
  | "interrupt"
  | "review"
  | "submission";
export type DraftStatus = "pending" | "superseded" | "approved" | "rejected";
export type Decision = "approve" | "edit" | "reject";
export type SubmissionStatus = "none" | "queued" | "delivered" | "failed";
export type Severity = "low" | "medium" | "high";

export interface User {
  id: number;
  username: string;
  role: Role;
  is_guest: boolean;
}

export interface CaseSummary {
  case_id: string;
  title: string;
  status: CaseStatus;
  created_at: string;
  evidence_count: number;
  latest_run_status: RunStatus | null;
}

export interface CreateCaseResponse {
  case_id: string;
  status: CaseStatus;
}

export interface Citation {
  evidence_id: string;
  locator: string;
}

export interface ExtractedField {
  name: string;
  value: string;
  locator: string;
}

export interface EvidenceItem {
  evidence_id: string;
  kind: EvidenceKind;
  filename: string;
  sha256: string;
  size: number;
  created_at: string;
}

export interface EvidenceChunk {
  locator: string;
  text: string;
}

export interface EvidenceDetail extends EvidenceItem {
  fields: ExtractedField[];
  chunks: EvidenceChunk[];
  flags: string[];
}

export interface EvidenceExcerpt {
  evidence_id: string;
  locator: string;
  text: string;
}

export interface UploadEvidenceResponse {
  evidence_id: string;
  kind: EvidenceKind;
  filename: string;
  sha256: string;
  size: number;
}

export interface RunSummary {
  run_id: string;
  status: RunStatus;
  created_at: string;
  risk: Risk | null;
}

export interface CaseDetail {
  case_id: string;
  title: string;
  status: CaseStatus;
  owner: string;
  reviewer: string;
  created_at: string;
  evidence: EvidenceItem[];
  reference_sources: EvidenceItem[];
  runs: RunSummary[];
}

export interface CreateRunResponse {
  run_id: string;
  status: RunStatus;
  status_url: string;
}

export interface PlannedCheck {
  check_id: string;
  kind: CheckKind;
  rationale: string;
  status: CheckOutcome;
  added_by_revision: number | null;
}

export interface CheckResult {
  check_id: string;
  kind: CheckKind;
  outcome: CheckOutcome;
  detail: string;
  citations: Citation[];
}

export interface RunEvent {
  seq: number;
  ts: string;
  node: string;
  type: EventType;
  summary: string;
  payload: Record<string, unknown>;
}

export interface Claim {
  claim_id: string;
  text: string;
  asserted_value: string | null;
  citations: Citation[];
  supported: boolean;
}

export interface Unknown {
  text: string;
  reason: string;
}

export interface Report {
  risk: Risk;
  summary: string;
  findings: Claim[];
  counterevidence: Claim[];
  unknowns: Unknown[];
}

export interface TicketFinding {
  text: string;
  citations: Citation[];
}

export interface TicketPayload {
  title: string;
  severity: Severity;
  vendor_name: string;
  invoice_id: string;
  amount: string;
  currency: string;
  summary: string;
  findings: TicketFinding[];
  recommended_action: string;
}

export interface Submission {
  status: SubmissionStatus;
  receipt_id: string | null;
  delivered_at: string | null;
  attempts: number;
}

export interface TicketDraft {
  run_id: string;
  version: number;
  status: DraftStatus;
  created_by: string;
  created_at: string;
  payload: TicketPayload;
  payload_sha256: string;
  destination: string;
  submission: Submission;
}

export interface Usage {
  llm_calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
}

export interface Budget {
  iterations_used: number;
  max_iterations: number;
  elapsed_s: number;
  timeout_s: number;
}

export interface RunDetail {
  run_id: string;
  case_id: string;
  status: RunStatus;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  plan: PlannedCheck[];
  checks_completed: CheckResult[];
  unresolved_questions: string[];
  events: RunEvent[];
  report: Report | null;
  ticket: TicketDraft | null;
  ticket_versions: TicketDraft[];
  usage: Usage;
  budget: Budget;
  error: string | null;
}

export interface TicketEdits {
  title?: string;
  severity?: Severity;
  summary?: string;
  recommended_action?: string;
}

export interface ReviewRequest {
  run_id: string;
  draft_version: number;
  decision: Decision;
  edits?: TicketEdits;
  comment?: string;
}

export interface ReviewResponse {
  review_id: string;
  decision: Decision;
  draft_version: number;
  new_version: number | null;
  submission_status: SubmissionStatus;
}
