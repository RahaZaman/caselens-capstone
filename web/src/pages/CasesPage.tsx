import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { api, errorMessage } from "../api/client";
import type { CaseSummary } from "../api/types";
import { Badge, ErrorBanner, Panel, RunStatusBadge, formatTime } from "../components/ui";

export default function CasesPage() {
  const navigate = useNavigate();
  const [cases, setCases] = useState<CaseSummary[] | null>(null);
  const [title, setTitle] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .listCases()
      .then(setCases)
      .catch((err) => setError(errorMessage(err)));
  }, []);

  async function create(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const res = await api.createCase(title);
      navigate(`/cases/${res.case_id}`);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <ErrorBanner message={error} onClose={() => setError(null)} />
      <Panel title="New case">
        <form onSubmit={create} className="flex gap-2">
          <input
            className="flex-1 rounded border border-slate-300 px-3 py-1.5 text-sm"
            placeholder="e.g. Acme Industrial Supply — INV-20931"
            value={title}
            maxLength={200}
            onChange={(e) => setTitle(e.target.value)}
            required
          />
          <button disabled={busy} className="rounded bg-teal-700 px-4 py-1.5 text-sm font-medium text-white hover:bg-teal-800 disabled:opacity-50">
            Create case
          </button>
        </form>
      </Panel>

      <Panel title="Cases">
        {!cases ? (
          <p className="text-sm text-slate-500">Loading…</p>
        ) : cases.length === 0 ? (
          <p className="text-sm text-slate-500">No cases yet.</p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
                <th className="pb-2">Case</th>
                <th className="pb-2">Title</th>
                <th className="pb-2">Status</th>
                <th className="pb-2">Evidence</th>
                <th className="pb-2">Latest run</th>
                <th className="pb-2">Created</th>
              </tr>
            </thead>
            <tbody>
              {cases.map((c) => (
                <tr key={c.case_id} className="border-t border-slate-100 hover:bg-slate-50">
                  <td className="py-2 font-mono">
                    <Link className="text-teal-800 hover:underline" to={`/cases/${c.case_id}`}>
                      {c.case_id}
                    </Link>
                  </td>
                  <td className="py-2">{c.title}</td>
                  <td className="py-2">
                    <Badge tone={c.status === "awaiting_review" ? "amber" : "slate"}>{c.status.replace("_", " ")}</Badge>
                  </td>
                  <td className="py-2">{c.evidence_count}</td>
                  <td className="py-2">{c.latest_run_status ? <RunStatusBadge status={c.latest_run_status} /> : "—"}</td>
                  <td className="py-2 text-slate-500">{formatTime(c.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </div>
  );
}
