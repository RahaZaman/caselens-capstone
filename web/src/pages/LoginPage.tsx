import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";

import { USE_MOCK, errorMessage } from "../api/client";
import { useAuth } from "../auth";

export default function LoginPage() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [username, setUsername] = useState("reviewer");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const from = (location.state as { from?: string } | null)?.from ?? "/cases";
  // guests may still sign in as a demo role (e.g. analyst, to show the 403 on review)
  if (user && !user.is_guest) return <Navigate to={from} replace />;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(username, password);
      navigate(from, { replace: true });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-100 px-4">
      <form onSubmit={onSubmit} className="w-full max-w-sm space-y-4 rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <div>
          <h1 className="text-xl font-semibold text-teal-800">CaseLens</h1>
          <p className="text-sm text-slate-500">Sign in to review cases.</p>
        </div>
        <label className="block text-sm">
          <span className="text-slate-600">Username</span>
          <input
            className="mt-1 w-full rounded border border-slate-300 px-2 py-1.5"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="username"
            required
          />
        </label>
        <label className="block text-sm">
          <span className="text-slate-600">Password</span>
          <input
            type="password"
            className="mt-1 w-full rounded border border-slate-300 px-2 py-1.5"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            required
          />
        </label>
        {error && <p className="text-sm text-red-700">{error}</p>}
        <button disabled={busy} className="w-full rounded bg-teal-700 py-2 text-sm font-medium text-white hover:bg-teal-800 disabled:opacity-50">
          {busy ? "Signing in…" : "Sign in"}
        </button>
        {USE_MOCK && <p className="text-xs text-amber-700">Mock mode: use "reviewer" or "analyst" with any password.</p>}
      </form>
    </div>
  );
}
