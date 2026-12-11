import { useCallback, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { api, errorMessage } from "../api/client";
import type { RunDetail } from "../api/types";
import { Citations, EvidenceDrawerProvider } from "../components/EvidenceDrawer";
import PlanView from "../components/PlanView";
import ReportView from "../components/ReportView";
import TicketReview from "../components/TicketReview";
import TraceTimeline from "../components/TraceTimeline";
import { ErrorBanner, OutcomeBadge, Panel, RunStatusBadge, formatTime } from "../components/ui";
import { usePolling } from "../hooks/usePolling";

const ACTIVE = new Set(["queued", "running"]);

function needsPolling(run: RunDetail | null): boolean {
  if (!run) return true;
  if (ACTIVE.has(run.status)) return true;
  // keep polling briefly while an approved ticket is still being delivered
  return run.ticket?.submission.status === "queued";
}

export default function RunPage() {
  const { caseId = "", runId = "" } = useParams();
  const load = useCallback(() => api.getRun(caseId, runId), [caseId, runId]);
  const { data: run, error, refresh } = usePolling(load, 1000, needsPolling);
  const [hideLlm, setHideLlm] = useState(true);
  const [exportError, setExportError] = useState<string | null>(null);

  async function exportJson() {
    try {
      const data = await api.exportRun(caseId, runId);
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `caselens-${caseId}-${runId}.json`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setExportError(errorMessage(err));
    }
  }

  if (!run) {
    return (
      <div>
        <ErrorBanner message={error} />
        {!error && <p className="text-sm text-slate-500">Loading run…</p>}
      </div>
    );
  }

  // After an approval/edit, poll again so the new version / delivery status shows up.
  const onTicketChanged = () => {
    void refresh();
    setTimeout(() => void refresh(), 1800);
  };

  const budgetPct = Math.min(100, (run.budget.iterations_used / run.budget.max_iterations) * 100);
  const timePct = Math.min(100, (run.budget.elapsed_s / run.budget.timeout_s) * 100);

  return (
    <EvidenceDrawerProvider caseId={caseId}>
      <div className="space-y-6">
        <ErrorBanner message={error ?? exportError} onClose={() => setExportError(null)} />

        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <Link to={`/cases/${caseId}`} className="text-xs text-slate-500 hover:underline">
              ← case {caseId}
            </Link>
            <h1 className="flex items-center gap-3 text-xl font-semibold">
              Investigation <span className="font-mono text-slate-500">{run.run_id}</span> <RunStatusBadge status={run.status} />
            </h1>
            <p className="text-xs text-slate-500">
              queued {formatTime(run.created_at)} · started {formatTime(run.started_at)} · finished {formatTime(run.finished_at)}
            </p>
          </div>
          <div className="flex items-center gap-6 text-xs text-slate-600">
            <Meter label={`iterations ${run.budget.iterations_used}/${run.budget.max_iterations}`} pct={budgetPct} />
            <Meter label={`time ${run.budget.elapsed_s.toFixed(1)}s/${run.budget.timeout_s}s`} pct={timePct} />
            <div>
              <div>
                {run.usage.llm_calls} LLM calls · {run.usage.input_tokens.toLocaleString()} in / {run.usage.output_tokens.toLocaleString()} out
              </div>
              <div>est. cost ${run.usage.cost_usd.toFixed(4)}</div>
            </div>
            <button onClick={exportJson} className="rounded border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50">
              Export JSON
            </button>
          </div>
        </div>

        {run.error && <ErrorBanner message={`Run failed: ${run.error}`} />}

        {/* single mount point so review state (e.g. the retry button) survives status changes */}
        {run.ticket && (
          <Panel
            title={run.status === "awaiting_review" ? "Human review required" : "Ticket"}
            className={run.status === "awaiting_review" ? "border-amber-300" : ""}
          >
            <TicketReview caseId={caseId} run={run} onChanged={onTicketChanged} />
          </Panel>
        )}

        {run.report && (
          <Panel title="Investigation report">
            <ReportView report={run.report} />
            {run.unresolved_questions.length > 0 && (
              <div className="mt-4 border-t border-slate-100 pt-3 text-sm">
                <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">Unresolved questions</h3>
                <ul className="list-disc pl-5">
                  {run.unresolved_questions.map((q) => (
                    <li key={q}>{q}</li>
                  ))}
                </ul>
              </div>
            )}
          </Panel>
        )}

        <div className="grid gap-6 lg:grid-cols-[24rem_1fr]">
          <div className="space-y-6">
            <Panel title="Plan">
              <PlanView plan={run.plan} />
            </Panel>
            <Panel title="Checks completed">
              {run.checks_completed.length === 0 ? (
                <p className="text-sm text-slate-500">None yet.</p>
              ) : (
                <ul className="space-y-2 text-sm">
                  {run.checks_completed.map((c) => (
                    <li key={`${c.check_id}-${c.outcome}`}>
                      <div className="flex items-center gap-2">
                        <span className="font-mono">{c.kind}</span>
                        <OutcomeBadge outcome={c.outcome} />
                      </div>
                      <p className="text-xs text-slate-600">
                        {c.detail} <Citations citations={c.citations} />
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>

          <Panel
            title="Agent trace"
            actions={
              <label className="flex items-center gap-1 text-xs text-slate-500">
                <input type="checkbox" checked={hideLlm} onChange={(e) => setHideLlm(e.target.checked)} /> hide LLM calls
              </label>
            }
          >
            <TraceTimeline events={run.events} hideLlmCalls={hideLlm} />
          </Panel>
        </div>
      </div>
    </EvidenceDrawerProvider>
  );
}

function Meter({ label, pct }: { label: string; pct: number }) {
  return (
    <div className="w-32">
      <div className="mb-1">{label}</div>
      <div className="h-1.5 rounded bg-slate-200">
        <div className={`h-1.5 rounded ${pct >= 100 ? "bg-red-500" : "bg-teal-600"}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}
