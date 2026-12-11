import { useRef, useState } from "react";

import { api, errorMessage } from "../api/client";

// No `accept` filter on purpose: the server-side G1 guardrail is the real control, and the
// demo shows an unsupported file being rejected by the API (415), not hidden by the browser.

interface Result {
  name: string;
  ok: boolean;
  message: string;
}

export default function UploadDropzone({ caseId, onUploaded }: { caseId: string; onUploaded: () => void }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<Result[]>([]);

  async function upload(files: FileList | null) {
    if (!files || files.length === 0) return;
    setBusy(true);
    const out: Result[] = [];
    for (const file of Array.from(files)) {
      try {
        const res = await api.uploadEvidence(caseId, file);
        out.push({ name: file.name, ok: true, message: `stored as ${res.evidence_id} (${res.kind})` });
      } catch (err) {
        out.push({ name: file.name, ok: false, message: `rejected — ${errorMessage(err)}` });
      }
    }
    setResults(out);
    setBusy(false);
    onUploaded();
  }

  return (
    <div>
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          void upload(e.dataTransfer.files);
        }}
        onClick={() => inputRef.current?.click()}
        className={`cursor-pointer rounded-lg border-2 border-dashed px-4 py-6 text-center text-sm transition ${
          dragging ? "border-teal-500 bg-teal-50" : "border-slate-300 hover:border-slate-400"
        }`}
      >
        <p className="font-medium text-slate-700">{busy ? "Uploading…" : "Drop files here or click to choose"}</p>
        <p className="mt-1 text-xs text-slate-500">Supported: email (.eml), text-based invoice PDF (.pdf), transaction export (.csv). Max 5 MB each.</p>
        <input
          ref={inputRef}
          type="file"
          multiple
          className="hidden"
          onChange={(e) => {
            void upload(e.target.files);
            e.target.value = "";
          }}
        />
      </div>
      {results.length > 0 && (
        <ul className="mt-3 space-y-1 text-sm">
          {results.map((r) => (
            <li key={r.name} className={r.ok ? "text-emerald-700" : "text-red-700"}>
              <span className="font-mono">{r.name}</span> — {r.message}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
