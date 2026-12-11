import type { ReactNode } from "react";

import type { CheckOutcome, DraftStatus, Risk, RunStatus, SubmissionStatus } from "../api/types";

type Tone = "slate" | "teal" | "amber" | "red" | "green" | "blue" | "violet";

const TONES: Record<Tone, string> = {
  slate: "bg-slate-100 text-slate-700",
  teal: "bg-teal-100 text-teal-800",
  amber: "bg-amber-100 text-amber-900",
  red: "bg-red-100 text-red-800",
  green: "bg-emerald-100 text-emerald-800",
  blue: "bg-sky-100 text-sky-800",
  violet: "bg-violet-100 text-violet-800",
};

export function Badge({ tone = "slate", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`inline-flex items-center rounded px-2 py-0.5 text-xs font-medium ${TONES[tone]}`}>{children}</span>;
}

const RUN_TONE: Record<RunStatus, Tone> = {
  queued: "slate",
  running: "blue",
  awaiting_review: "amber",
  completed: "green",
  failed: "red",
};

export function RunStatusBadge({ status }: { status: RunStatus }) {
  return <Badge tone={RUN_TONE[status]}>{status.replace("_", " ")}</Badge>;
}

const OUTCOME_TONE: Record<CheckOutcome, Tone> = {
  pending: "slate",
  pass: "green",
  fail: "red",
  inconclusive: "amber",
  skipped: "slate",
};

export function OutcomeBadge({ outcome }: { outcome: CheckOutcome }) {
  return <Badge tone={OUTCOME_TONE[outcome]}>{outcome}</Badge>;
}

const RISK_TONE: Record<Risk, Tone> = { escalate: "red", no_action: "green", insufficient_evidence: "amber" };

export function RiskBadge({ risk }: { risk: Risk }) {
  return <Badge tone={RISK_TONE[risk]}>{risk.replace("_", " ")}</Badge>;
}

const DRAFT_TONE: Record<DraftStatus, Tone> = { pending: "amber", superseded: "slate", approved: "green", rejected: "red" };

export function DraftBadge({ status }: { status: DraftStatus }) {
  return <Badge tone={DRAFT_TONE[status]}>{status}</Badge>;
}

const SUB_TONE: Record<SubmissionStatus, Tone> = { none: "slate", queued: "blue", delivered: "green", failed: "red" };

export function SubmissionBadge({ status }: { status: SubmissionStatus }) {
  return <Badge tone={SUB_TONE[status]}>{status === "none" ? "not submitted" : status}</Badge>;
}

export function ErrorBanner({ message, onClose }: { message: string | null; onClose?: () => void }) {
  if (!message) return null;
  return (
    <div role="alert" className="mb-4 flex items-start justify-between gap-4 rounded border border-red-200 bg-red-50 px-4 py-2 text-sm text-red-800">
      <span>{message}</span>
      {onClose && (
        <button className="text-red-600 hover:underline" onClick={onClose}>
          dismiss
        </button>
      )}
    </div>
  );
}

export function Panel({ title, actions, children, className = "" }: { title: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-lg border border-slate-200 bg-white ${className}`}>
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-2.5">
        <h2 className="text-sm font-semibold text-slate-800">{title}</h2>
        {actions}
      </div>
      <div className="p-4">{children}</div>
    </section>
  );
}

export function formatTime(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString();
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}
