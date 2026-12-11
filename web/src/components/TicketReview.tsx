import { useState } from "react";

import { api, errorMessage } from "../api/client";
import type { Decision, ReviewRequest, ReviewResponse, RunDetail, Severity, TicketDraft, TicketEdits } from "../api/types";
import { useAuth } from "../auth";
import { Citations } from "./EvidenceDrawer";
import { Badge, DraftBadge, ErrorBanner, SubmissionBadge, formatTime } from "./ui";

// Advanced feature #3 (human approval). The reviewer sees the EXACT redacted payload and the
// fixed destination before deciding. Approve/reject/edit go through the API policy gate; an
// edit creates a new version that must itself be reviewed. "Retry submission" re-sends the
// identical request with the same Idempotency-Key to demonstrate exactly-once delivery.

function idempotencyKey(caseId: string, body: ReviewRequest): string {
  const base = `${caseId}-${body.run_id}-v${body.draft_version}-${body.decision}`;
  if (body.decision !== "edit") return base;
  // edits with different content must not share a key (server would answer 409)
  let h = 0;
  const s = JSON.stringify(body.edits ?? {});
  for (let i = 0; i < s.length; i++) h = (Math.imul(31, h) + s.charCodeAt(i)) | 0;
  return `${base}-${(h >>> 0).toString(16)}`;
}

interface LastSent {
  body: ReviewRequest;
  key: string;
  response: ReviewResponse;
  replays: number;
  sameOutcome: boolean;
}

export default function TicketReview({ caseId, run, onChanged }: { caseId: string; run: RunDetail; onChanged: () => void }) {
  const { user } = useAuth();
  const ticket = run.ticket;
  const [editing, setEditing] = useState(false);
  const [edits, setEdits] = useState<TicketEdits>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [last, setLast] = useState<LastSent | null>(null);
  const [confirmReject, setConfirmReject] = useState(false);

  if (!ticket) return null;
  const canReview = run.status === "awaiting_review" && ticket.status === "pending";
  const isReviewer = user?.role === "reviewer";

  async function send(decision: Decision, extra: Partial<ReviewRequest> = {}) {
    if (!ticket) return;
    const body: ReviewRequest = { run_id: run.run_id, draft_version: ticket.version, decision, ...extra };
    const key = idempotencyKey(caseId, body);
    setBusy(true);
    setError(null);
    try {
      const response = await api.submitReview(caseId, body, key);
      setLast({ body, key, response, replays: 0, sameOutcome: true });
      setEditing(false);
      setEdits({});
      setConfirmReject(false);
      onChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function retry() {
    if (!last) return;
    setBusy(true);
    setError(null);
    try {
      const response = await api.submitReview(caseId, last.body, last.key);
      setLast({ ...last, replays: last.replays + 1, sameOutcome: response.review_id === last.response.review_id });
      onChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <ErrorBanner message={error} onClose={() => setError(null)} />

      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-semibold">Ticket draft v{ticket.version}</span>
        <DraftBadge status={ticket.status} />
        <span className="text-slate-500">by {ticket.created_by}</span>
        <span className="font-mono text-xs text-slate-400" title="payload sha256 — approval binds to this exact payload">
          sha256 {ticket.payload_sha256.slice(0, 12)}…
        </span>
      </div>

      <div className="rounded border border-slate-200 bg-slate-50 px-3 py-2 text-sm">
        <span className="text-slate-500">Destination (fixed by server config, not editable): </span>
        <span className="font-mono">{ticket.destination}</span>
      </div>

      {editing ? (
        <EditForm ticket={ticket} edits={edits} onChange={setEdits} />
      ) : (
        <PayloadView ticket={ticket} />
      )}

      {!isReviewer && canReview && (
        <p className="text-sm text-amber-800">Signed in as {user?.role}: only the assigned reviewer can approve (server returns 403).</p>
      )}

      {canReview && (
        <div className="flex flex-wrap gap-2">
          {editing ? (
            <>
              <button
                disabled={busy || Object.values(edits).every((v) => v === undefined || v === "")}
                onClick={() => send("edit", { edits })}
                className="rounded bg-teal-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-teal-800 disabled:opacity-50"
              >
                Save as v{ticket.version + 1}
              </button>
              <button onClick={() => { setEditing(false); setEdits({}); }} className="rounded border border-slate-300 px-3 py-1.5 text-sm">
                Cancel
              </button>
            </>
          ) : (
            <>
              <button
                disabled={busy}
                onClick={() => send("approve")}
                className="rounded bg-emerald-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-800 disabled:opacity-50"
              >
                Approve v{ticket.version} and send
              </button>
              <button disabled={busy} onClick={() => setEditing(true)} className="rounded border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50">
                Edit
              </button>
              {confirmReject ? (
                <>
                  <button disabled={busy} onClick={() => send("reject")} className="rounded bg-red-700 px-3 py-1.5 text-sm font-medium text-white">
                    Confirm reject (no ticket will be sent)
                  </button>
                  <button onClick={() => setConfirmReject(false)} className="text-sm text-slate-500 hover:underline">
                    cancel
                  </button>
                </>
              ) : (
                <button disabled={busy} onClick={() => setConfirmReject(true)} className="rounded border border-red-300 px-3 py-1.5 text-sm text-red-700 hover:bg-red-50">
                  Reject
                </button>
              )}
            </>
          )}
        </div>
      )}

      <SubmissionPanel run={run} />

      {last && (
        <div className="rounded border border-slate-200 px-3 py-2 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <span>
              Last review: <span className="font-mono">{last.response.review_id}</span> · {last.response.decision} v{last.response.draft_version}
              {last.response.new_version ? ` → v${last.response.new_version}` : ""}
            </span>
            <span className="font-mono text-xs text-slate-400">Idempotency-Key {last.key}</span>
            {last.response.decision === "approve" && (
              <button disabled={busy} onClick={retry} className="rounded border border-slate-300 px-2 py-0.5 text-xs hover:bg-slate-50">
                Retry submission (same key)
              </button>
            )}
          </div>
          {last.replays > 0 && (
            <p className={`mt-1 text-xs ${last.sameOutcome ? "text-emerald-700" : "text-red-700"}`}>
              Retried {last.replays}× — {last.sameOutcome ? "server returned the original outcome; no duplicate submission." : "server returned a different outcome!"}
            </p>
          )}
        </div>
      )}
    </div>
  );
}

function PayloadView({ ticket }: { ticket: TicketDraft }) {
  const p = ticket.payload;
  return (
    <dl className="grid grid-cols-[10rem_1fr] gap-x-4 gap-y-1.5 text-sm">
      <dt className="text-slate-500">Title</dt>
      <dd>{p.title}</dd>
      <dt className="text-slate-500">Severity</dt>
      <dd>
        <Badge tone={p.severity === "high" ? "red" : p.severity === "medium" ? "amber" : "slate"}>{p.severity}</Badge>
      </dd>
      <dt className="text-slate-500">Vendor / invoice</dt>
      <dd>
        {p.vendor_name} · <span className="font-mono">{p.invoice_id}</span> · {p.currency} {p.amount}
      </dd>
      <dt className="text-slate-500">Summary</dt>
      <dd className="whitespace-pre-wrap">{p.summary}</dd>
      <dt className="text-slate-500">Findings</dt>
      <dd>
        <ul className="list-disc space-y-1 pl-4">
          {p.findings.map((f) => (
            <li key={f.text}>
              {f.text} <Citations citations={f.citations} />
            </li>
          ))}
        </ul>
      </dd>
      <dt className="text-slate-500">Recommended action</dt>
      <dd className="whitespace-pre-wrap">{p.recommended_action}</dd>
    </dl>
  );
}

function EditForm({ ticket, edits, onChange }: { ticket: TicketDraft; edits: TicketEdits; onChange: (e: TicketEdits) => void }) {
  const p = ticket.payload;
  const field = "w-full rounded border border-slate-300 px-2 py-1 text-sm";
  return (
    <div className="space-y-3 text-sm">
      <label className="block">
        <span className="text-slate-600">Title</span>
        <input className={field} maxLength={200} defaultValue={p.title} onChange={(e) => onChange({ ...edits, title: e.target.value })} />
      </label>
      <label className="block">
        <span className="text-slate-600">Severity</span>
        <select className={field} defaultValue={p.severity} onChange={(e) => onChange({ ...edits, severity: e.target.value as Severity })}>
          <option value="low">low</option>
          <option value="medium">medium</option>
          <option value="high">high</option>
        </select>
      </label>
      <label className="block">
        <span className="text-slate-600">Summary</span>
        <textarea className={field} rows={4} maxLength={4000} defaultValue={p.summary} onChange={(e) => onChange({ ...edits, summary: e.target.value })} />
      </label>
      <label className="block">
        <span className="text-slate-600">Recommended action</span>
        <textarea className={field} rows={2} maxLength={1000} defaultValue={p.recommended_action} onChange={(e) => onChange({ ...edits, recommended_action: e.target.value })} />
      </label>
      <p className="text-xs text-slate-500">
        Vendor, invoice, amount, findings and destination are not editable here. The server re-applies redaction (G6) to edits.
      </p>
    </div>
  );
}

function SubmissionPanel({ run }: { run: RunDetail }) {
  const delivered = run.ticket_versions.filter((t) => t.submission.status === "delivered").length;
  const t = run.ticket;
  if (!t) return null;
  return (
    <div className="rounded border border-slate-200 px-3 py-2 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-slate-600">Submission:</span>
        <SubmissionBadge status={t.submission.status} />
        {t.submission.receipt_id && (
          <span>
            receipt <span className="font-mono">{t.submission.receipt_id}</span> at {formatTime(t.submission.delivered_at)}
          </span>
        )}
        <span className="ml-auto text-xs text-slate-500">tickets delivered for this run: {delivered}</span>
      </div>
      {t.status === "rejected" && <p className="mt-1 text-xs text-slate-600">Draft rejected — nothing was sent.</p>}
    </div>
  );
}
