import { ApiError } from "./errors";
import { mockApi } from "./mock";
import type {
  CaseDetail,
  CaseSummary,
  CreateCaseResponse,
  CreateRunResponse,
  EvidenceDetail,
  EvidenceExcerpt,
  ReviewRequest,
  ReviewResponse,
  RunDetail,
  UploadEvidenceResponse,
  User,
} from "./types";

export const USE_MOCK = import.meta.env.VITE_USE_MOCK === "true";

const BASE = "/api/v1";

export { ApiError, errorMessage } from "./errors";

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { credentials: "same-origin", ...init });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
      else if (body.detail) detail = JSON.stringify(body.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

function json(method: string, body: unknown, headers: Record<string, string> = {}): RequestInit {
  return { method, headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body) };
}

export interface Api {
  login(username: string, password: string): Promise<User>;
  /** Open access: start a guest workspace. Rejects with 404 when the server requires a login. */
  guest(): Promise<User>;
  logout(): Promise<void>;
  me(): Promise<User>;
  listCases(): Promise<CaseSummary[]>;
  createCase(title: string): Promise<CreateCaseResponse>;
  getCase(caseId: string): Promise<CaseDetail>;
  uploadEvidence(caseId: string, file: File): Promise<UploadEvidenceResponse>;
  getEvidence(caseId: string, evidenceId: string): Promise<EvidenceDetail>;
  getExcerpt(caseId: string, evidenceId: string, locator: string): Promise<EvidenceExcerpt>;
  createRun(caseId: string): Promise<CreateRunResponse>;
  getRun(caseId: string, runId: string): Promise<RunDetail>;
  exportRun(caseId: string, runId: string): Promise<unknown>;
  submitReview(caseId: string, body: ReviewRequest, idempotencyKey: string): Promise<ReviewResponse>;
}

const httpApi: Api = {
  login: (username, password) => request("/auth/login", json("POST", { username, password })),
  guest: () => request("/auth/guest", { method: "POST" }),
  logout: () => request("/auth/logout", { method: "POST" }),
  me: () => request("/auth/me"),
  listCases: () => request("/cases"),
  createCase: (title) => request("/cases", json("POST", { title })),
  getCase: (caseId) => request(`/cases/${encodeURIComponent(caseId)}`),
  uploadEvidence: (caseId, file) => {
    const form = new FormData();
    form.append("file", file);
    return request(`/cases/${encodeURIComponent(caseId)}/evidence`, { method: "POST", body: form });
  },
  getEvidence: (caseId, evidenceId) =>
    request(`/cases/${encodeURIComponent(caseId)}/evidence/${encodeURIComponent(evidenceId)}`),
  getExcerpt: (caseId, evidenceId, locator) =>
    request(
      `/cases/${encodeURIComponent(caseId)}/evidence/${encodeURIComponent(evidenceId)}?locator=${encodeURIComponent(locator)}`,
    ),
  createRun: (caseId) => request(`/cases/${encodeURIComponent(caseId)}/runs`, { method: "POST" }),
  getRun: (caseId, runId) => request(`/cases/${encodeURIComponent(caseId)}/runs/${encodeURIComponent(runId)}`),
  exportRun: (caseId, runId) =>
    request(`/cases/${encodeURIComponent(caseId)}/runs/${encodeURIComponent(runId)}/export`),
  submitReview: (caseId, body, idempotencyKey) =>
    request(`/cases/${encodeURIComponent(caseId)}/reviews`, json("POST", body, { "Idempotency-Key": idempotencyKey })),
};

export const api: Api = USE_MOCK ? mockApi : httpApi;
