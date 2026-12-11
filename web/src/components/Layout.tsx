import { Link, Outlet, useNavigate } from "react-router-dom";

import { USE_MOCK } from "../api/client";
import { useAuth } from "../auth";

export default function Layout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  return (
    <div className="min-h-screen">
      {USE_MOCK && (
        <div className="bg-amber-100 px-4 py-1 text-center text-xs text-amber-900">
          Mock mode — in-browser fake API with synthetic data. No backend is being called.
        </div>
      )}
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-6 py-3">
          <Link to="/cases" className="flex items-baseline gap-2">
            <span className="text-lg font-semibold text-teal-800">CaseLens</span>
            <span className="text-xs text-slate-500">suspicious invoice review</span>
          </Link>
          {user?.is_guest ? (
            <p className="text-right text-xs text-slate-500">
              Open demo: your cases are visible only in this browser.
              <br />
              Upload synthetic files only, never real invoices.
            </p>
          ) : (
            <div className="flex items-center gap-4 text-sm">
              <span className="text-slate-600">
                {user?.username} <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">{user?.role}</span>
              </span>
              <button
                className="rounded border border-slate-300 px-3 py-1 hover:bg-slate-50"
                onClick={async () => {
                  await logout();
                  navigate("/login");
                }}
              >
                Sign out
              </button>
            </div>
          )}
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-6 py-6">
        <Outlet />
      </main>
    </div>
  );
}
