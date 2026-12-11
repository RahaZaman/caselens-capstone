import { createContext, useCallback, useContext, useState, type ReactNode } from "react";

import { api, errorMessage } from "../api/client";
import type { Citation, EvidenceExcerpt } from "../api/types";

// Clicking any citation chip opens this side drawer with the exact cited excerpt,
// fetched from the API (which re-checks case access). Text is rendered as plain text —
// never as HTML — because evidence is untrusted (guardrail G3).

interface DrawerApi {
  open(citation: Citation): void;
}

const DrawerContext = createContext<DrawerApi | null>(null);

export function EvidenceDrawerProvider({ caseId, children }: { caseId: string; children: ReactNode }) {
  const [citation, setCitation] = useState<Citation | null>(null);
  const [excerpt, setExcerpt] = useState<EvidenceExcerpt | null>(null);
  const [error, setError] = useState<string | null>(null);

  const open = useCallback(
    (c: Citation) => {
      setCitation(c);
      setExcerpt(null);
      setError(null);
      api
        .getExcerpt(caseId, c.evidence_id, c.locator)
        .then(setExcerpt)
        .catch((err) => setError(errorMessage(err)));
    },
    [caseId],
  );

  return (
    <DrawerContext.Provider value={{ open }}>
      {children}
      {citation && (
        <div className="fixed inset-0 z-40 flex justify-end bg-slate-900/20" onClick={() => setCitation(null)}>
          <aside
            className="h-full w-full max-w-lg overflow-y-auto border-l border-slate-200 bg-white p-5 shadow-xl"
            onClick={(e) => e.stopPropagation()}
            aria-label="Cited source"
          >
            <div className="mb-4 flex items-center justify-between">
              <h3 className="font-semibold">
                Source {citation.evidence_id} · {citation.locator}
              </h3>
              <button className="text-sm text-slate-500 hover:underline" onClick={() => setCitation(null)}>
                close
              </button>
            </div>
            {error && <p className="text-sm text-red-700">{error}</p>}
            {!error && !excerpt && <p className="text-sm text-slate-500">Loading excerpt…</p>}
            {excerpt && (
              <pre className="whitespace-pre-wrap rounded border border-slate-200 bg-slate-50 p-3 font-mono text-sm leading-relaxed">{excerpt.text}</pre>
            )}
            <p className="mt-4 text-xs text-slate-500">
              Shown as inert text. Links are defanged and never fetched. Verify this record before deciding.
            </p>
          </aside>
        </div>
      )}
    </DrawerContext.Provider>
  );
}

export function useEvidenceDrawer(): DrawerApi {
  const ctx = useContext(DrawerContext);
  if (!ctx) throw new Error("useEvidenceDrawer outside EvidenceDrawerProvider");
  return ctx;
}

export function CitationChip({ citation }: { citation: Citation }) {
  const drawer = useEvidenceDrawer();
  return (
    <button
      type="button"
      onClick={() => drawer.open(citation)}
      className="mx-0.5 inline-flex items-center rounded border border-teal-200 bg-teal-50 px-1.5 py-0.5 font-mono text-[11px] text-teal-800 hover:bg-teal-100"
      title="Open cited source"
    >
      {citation.evidence_id}, {citation.locator}
    </button>
  );
}

export function Citations({ citations }: { citations: Citation[] }) {
  if (citations.length === 0) return null;
  return (
    <span className="whitespace-nowrap">
      {citations.map((c) => (
        <CitationChip key={`${c.evidence_id}|${c.locator}`} citation={c} />
      ))}
    </span>
  );
}
