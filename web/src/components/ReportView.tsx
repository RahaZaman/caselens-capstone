import type { Claim, Report } from "../api/types";
import { Citations } from "./EvidenceDrawer";
import { Badge, RiskBadge } from "./ui";

// Spec step 04: supported findings, counterevidence and unknowns are kept separate;
// every material claim links to an evidence id + locator.

function ClaimList({ claims, empty }: { claims: Claim[]; empty: string }) {
  if (claims.length === 0) return <p className="text-sm text-slate-500">{empty}</p>;
  return (
    <ul className="space-y-2">
      {claims.map((c) => (
        <li key={c.claim_id} className="text-sm leading-relaxed">
          {c.text} <Citations citations={c.citations} />
          {!c.supported && (
            <Badge tone="red">unsupported by citation</Badge>
          )}
        </li>
      ))}
    </ul>
  );
}

export default function ReportView({ report }: { report: Report }) {
  return (
    <div className="space-y-5">
      <div className="flex items-start gap-3">
        <RiskBadge risk={report.risk} />
        <p className="text-sm leading-relaxed">{report.summary}</p>
      </div>
      <div className="grid gap-4 md:grid-cols-3">
        <div>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-red-700">Supported findings</h3>
          <ClaimList claims={report.findings} empty="No concerns found." />
        </div>
        <div>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-emerald-700">Counterevidence</h3>
          <ClaimList claims={report.counterevidence} empty="None." />
        </div>
        <div>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-amber-700">Unknowns / evidence gaps</h3>
          {report.unknowns.length === 0 ? (
            <p className="text-sm text-slate-500">None.</p>
          ) : (
            <ul className="space-y-2 text-sm">
              {report.unknowns.map((u) => (
                <li key={u.text}>
                  {u.text} <Badge tone="amber">{u.reason.replaceAll("_", " ")}</Badge>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
