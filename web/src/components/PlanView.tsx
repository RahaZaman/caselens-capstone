import type { PlannedCheck } from "../api/types";
import { Badge, OutcomeBadge } from "./ui";

// Advanced feature #1 (planning + self-correction): checks inserted by a plan revision are
// highlighted so the reviewer can see the agent changed course.
export default function PlanView({ plan }: { plan: PlannedCheck[] }) {
  if (plan.length === 0) return <p className="text-sm text-slate-500">No plan yet.</p>;
  return (
    <ol className="space-y-2">
      {plan.map((p, i) => (
        <li
          key={p.check_id}
          className={`rounded border px-3 py-2 text-sm ${p.added_by_revision ? "border-violet-300 bg-violet-50" : "border-slate-200"}`}
        >
          <div className="flex flex-wrap items-center gap-2">
            <span className="w-5 text-slate-400">{i + 1}.</span>
            <span className="font-mono font-medium">{p.kind}</span>
            <OutcomeBadge outcome={p.status} />
            {p.added_by_revision && <Badge tone="violet">added by revision #{p.added_by_revision}</Badge>}
          </div>
          <p className="ml-7 mt-0.5 text-xs text-slate-600">{p.rationale}</p>
        </li>
      ))}
    </ol>
  );
}
