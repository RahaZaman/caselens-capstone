import { useState } from "react";

import type { Citation, EventType, RunEvent } from "../api/types";
import { Citations } from "./EvidenceDrawer";
import { Badge } from "./ui";

// The run trace: every node step the agent took, in order. Plan revisions (feature #1) and
// retrieval query/result pairs (feature #2) are visually distinct so they read clearly in the demo.

const TYPE_STYLE: Record<EventType, { tone: Parameters<typeof Badge>[0]["tone"]; label: string; row?: string }> = {
  plan: { tone: "teal", label: "plan" },
  plan_revision: { tone: "violet", label: "plan revision", row: "bg-violet-50" },
  check: { tone: "slate", label: "check" },
  retrieval_query: { tone: "blue", label: "retrieval query", row: "bg-sky-50" },
  retrieval_result: { tone: "blue", label: "retrieval result", row: "bg-sky-50" },
  assessment: { tone: "amber", label: "assessment" },
  guardrail: { tone: "red", label: "guardrail" },
  llm_call: { tone: "slate", label: "llm call" },
  budget: { tone: "red", label: "budget" },
  interrupt: { tone: "amber", label: "awaiting human", row: "bg-amber-50" },
  review: { tone: "green", label: "review" },
  submission: { tone: "green", label: "submission" },
};

function citationsOf(e: RunEvent): Citation[] {
  const raw = (e.payload.citations ?? e.payload.hits) as unknown;
  return Array.isArray(raw) ? (raw.filter((x) => x && typeof x === "object" && "evidence_id" in x) as Citation[]) : [];
}

export default function TraceTimeline({ events, hideLlmCalls }: { events: RunEvent[]; hideLlmCalls: boolean }) {
  const [open, setOpen] = useState<number | null>(null);
  const shown = hideLlmCalls ? events.filter((e) => e.type !== "llm_call") : events;
  if (shown.length === 0) return <p className="text-sm text-slate-500">Waiting for the worker to start…</p>;

  return (
    <ol className="divide-y divide-slate-100 text-sm">
      {shown.map((e) => {
        const style = TYPE_STYLE[e.type];
        const cites = citationsOf(e);
        return (
          <li key={e.seq} className={`px-2 py-2 ${style.row ?? ""}`}>
            <div className="flex flex-wrap items-center gap-2">
              <span className="w-6 text-right font-mono text-xs text-slate-400">{e.seq}</span>
              <Badge tone={style.tone}>{style.label}</Badge>
              <span className="font-mono text-xs text-slate-400">{e.node}</span>
              <span className="flex-1">{e.summary}</span>
              <Citations citations={cites} />
              {Object.keys(e.payload).length > 0 && (
                <button className="text-xs text-slate-500 hover:underline" onClick={() => setOpen(open === e.seq ? null : e.seq)}>
                  {open === e.seq ? "hide" : "details"}
                </button>
              )}
            </div>
            {open === e.seq && (
              <pre className="ml-8 mt-2 overflow-x-auto rounded bg-slate-900 p-2 font-mono text-xs text-slate-100">
                {JSON.stringify(e.payload, null, 2)}
              </pre>
            )}
          </li>
        );
      })}
    </ol>
  );
}
