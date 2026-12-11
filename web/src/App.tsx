import { Navigate, Route, Routes } from "react-router-dom";

import { RequireAuth } from "./auth";
import Layout from "./components/Layout";
import CasePage from "./pages/CasePage";
import CasesPage from "./pages/CasesPage";
import LoginPage from "./pages/LoginPage";
import RunPage from "./pages/RunPage";

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        element={
          <RequireAuth>
            <Layout />
          </RequireAuth>
        }
      >
        <Route path="/" element={<Navigate to="/cases" replace />} />
        <Route path="/cases" element={<CasesPage />} />
        <Route path="/cases/:caseId" element={<CasePage />} />
        <Route path="/cases/:caseId/runs/:runId" element={<RunPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/cases" replace />} />
    </Routes>
  );
}
