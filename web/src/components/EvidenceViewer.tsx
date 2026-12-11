import { useEffect, useState } from "react";

import { api, errorMessage } from "../api/client";
import type { EvidenceDetail } from "../api/types";
import { Badge, formatBytes } from "./ui";

// Extracted fields sit beside their original source locators (spec step 02 "Extract").
export default function EvidenceViewer({ caseId, evidenceId }: { caseId: string; evidenceId: string }) {
  const [detail, setDetail] = useState<EvidenceDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setDetail(null);
    setError(null);
    api
      .getEvidence(caseId, evidenceId)
      .then(setDetail)
      .catch((err) => setError(errorMessage(err)));
  }, [caseId, evidenceId]);

  if (error) return <p className="text-sm text-red-700">{error}</p>;
  if (!detail) return <p className="text-sm text-slate-500">Loading {evidenceId}…</p>;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-mono font-semibold">{detail.evidence_id}</span>
        <Badge>{detail.kind}</Badge>
        <span className="text-slate-600">{detail.filename}</span>
        <span className="text-slate-400">· {formatBytes(detail.size)}</span>
        <span className="font-mono text-xs text-slate-400" title="sha256">
          {detail.sha256.slice(0, 12)}…
        </span>
        {detail.flags.map((f) => (
          <Badge key={f} tone="red">
            ⚠ {f.replaceAll("_", " ")}
          </Badge>
        ))}
      </div>

      {detail.fields.length > 0 && (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="pb-1">Field</th>
              <th className="pb-1">Value</th>
              <th className="pb-1">Source location</th>
            </tr>
          </thead>
          <tbody>
            {detail.fields.map((f) => (
              <tr key={`${f.name}|${f.locator}|${f.value}`} className="border-t border-slate-100">
                <td className="py-1 pr-3 text-slate-600">{f.name.replaceAll("_", " ")}</td>
                <td className="py-1 pr-3 font-mono">{f.value}</td>
                <td className="py-1 font-mono text-xs text-teal-800">{f.locator}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <div>
        <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">Source text (inert)</h4>
        <div className="max-h-80 overflow-y-auto rounded border border-slate-200 bg-slate-50">
          {detail.chunks.map((ch) => (
            <div key={ch.locator} className="flex gap-3 border-b border-slate-100 px-3 py-1.5 last:border-0">
              <span className="w-24 shrink-0 font-mono text-xs text-slate-400">{ch.locator}</span>
              <pre className="whitespace-pre-wrap font-mono text-xs">{ch.text}</pre>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
