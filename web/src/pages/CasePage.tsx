import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api, errorMessage } from "../api/client";
import type { CaseDetail, EvidenceItem } from "../api/types";
import EvidenceViewer from "../components/EvidenceViewer";
import UploadDropzone from "../components/UploadDropzone";
import { Badge, ErrorBanner, Panel, RiskBadge, RunStatusBadge, formatBytes, formatTime } from "../components/ui";

export default function CasePage() {
  const { caseId = "" } = useParams();
  const navigate = useNavigate();
  const [detail, setDetail] = useState<CaseDetail | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  const load = useCallback(() => {
    api
      .getCase(caseId)
      .then((d) => {
        setDetail(d);
        setSelected((cur) => cur ?? d.evidence[0]?.evidence_id ?? null);
      })
      .catch((err) => setError(errorMessage(err)));
  }, [caseId]);

  useEffect(load, [load]);

  async function startRun() {
    setStarting(true);
    setError(null);
    try {
      const res = await api.createRun(caseId);
      navigate(`/cases/${caseId}/runs/${res.run_id}`);
    } catch (err) {
      setError(errorMessage(err));
      setStarting(false);
    }
  }

  if (!detail) {
    return (
      <div>
        <ErrorBanner message={error} />
        {!error && <p className="text-sm text-slate-500">Loading case…</p>}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <ErrorBanner message={error} onClose={() => setError(null)} />

      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link to="/cases" className="text-xs text-slate-500 hover:underline">
            ← all cases
          </Link>
          <h1 className="text-xl font-semibold">
            <span className="font-mono text-slate-500">{detail.case_id}</span> {detail.title}
          </h1>
          <p className="text-xs text-slate-500">
            owner {detail.owner} · reviewer {detail.reviewer} · created {formatTime(detail.created_at)} · <Badge>{detail.status.replace("_", " ")}</Badge>
          </p>
        </div>
        <button
          onClick={startRun}
          disabled={starting || detail.evidence.length === 0}
          className="rounded bg-teal-700 px-4 py-2 text-sm font-medium text-white hover:bg-teal-800 disabled:opacity-50"
          title={detail.evidence.length === 0 ? "Upload evidence first" : "Queue an investigation against a snapshot of the current evidence"}
        >
          {starting ? "Queuing…" : "Start investigation"}
        </button>
      </div>

      <div className="grid gap-6 lg:grid-cols-[22rem_1fr]">
        <div className="space-y-6">
          <Panel title="Upload evidence">
            <UploadDropzone caseId={caseId} onUploaded={load} />
          </Panel>

          <Panel title={`Case evidence (${detail.evidence.length})`}>
            <EvidenceList items={detail.evidence} selected={selected} onSelect={setSelected} empty="No evidence uploaded yet." />
          </Panel>

          <Panel title="Reference sources (read-only)">
            <EvidenceList items={detail.reference_sources} selected={selected} onSelect={setSelected} empty="Not seeded." />
          </Panel>

          <Panel title="Investigations">
            {detail.runs.length === 0 ? (
              <p className="text-sm text-slate-500">No runs yet.</p>
            ) : (
              <ul className="space-y-1 text-sm">
                {[...detail.runs].reverse().map((r) => (
                  <li key={r.run_id} className="flex items-center gap-2">
                    <Link to={`/cases/${caseId}/runs/${r.run_id}`} className="font-mono text-teal-800 hover:underline">
                      {r.run_id}
                    </Link>
                    <RunStatusBadge status={r.status} />
                    {r.risk && <RiskBadge risk={r.risk} />}
                    <span className="ml-auto text-xs text-slate-400">{formatTime(r.created_at)}</span>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>

        <Panel title="Extracted fields and source">
          {selected ? <EvidenceViewer caseId={caseId} evidenceId={selected} /> : <p className="text-sm text-slate-500">Select an evidence item.</p>}
        </Panel>
      </div>
    </div>
  );
}

function EvidenceList({
  items,
  selected,
  onSelect,
  empty,
}: {
  items: EvidenceItem[];
  selected: string | null;
  onSelect: (id: string) => void;
  empty: string;
}) {
  if (items.length === 0) return <p className="text-sm text-slate-500">{empty}</p>;
  return (
    <ul className="space-y-1 text-sm">
      {items.map((e) => (
        <li key={e.evidence_id}>
          <button
            onClick={() => onSelect(e.evidence_id)}
            className={`flex w-full items-center gap-2 rounded px-2 py-1 text-left ${selected === e.evidence_id ? "bg-teal-50" : "hover:bg-slate-50"}`}
          >
            <span className="w-10 font-mono font-medium">{e.evidence_id}</span>
            <Badge>{e.kind}</Badge>
            <span className="truncate">{e.filename}</span>
            <span className="ml-auto text-xs text-slate-400">{formatBytes(e.size)}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}
