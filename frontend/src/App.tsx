import { useEffect } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, fetchMe, logout, SIGNED_OUT_EVENT, type User } from "./api";

import NotificationBell from "./components/NotificationBell";
import Sidebar from "./components/Sidebar";
import CommandCenter from "./pages/CommandCenter";
import Dashboard from "./pages/Dashboard";
import JobDetailPage from "./pages/JobDetail";
import Jobs from "./pages/Jobs";
import LoginPage from "./pages/Login";
import Opportunities from "./pages/Opportunities";
import Outlook from "./pages/Outlook";
import Requirements from "./pages/Requirements";
import AdminUsers from "./pages/AdminUsers";
import AgentsHealth from "./pages/AgentsHealth";
import AuditLog from "./pages/AuditLog";
import Companies from "./pages/Companies";
import Reports from "./pages/Reports";
import ResetPasswordPage from "./pages/ResetPassword";
import Sources from "./pages/Sources";
import Targets from "./pages/Targets";

export default function App() {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const wide = pathname === "/jobs"; // the jobs list + detail view needs the room
  const queryClient = useQueryClient();
  const me = useQuery({
    queryKey: ["me"],
    queryFn: async (): Promise<User | null> => {
      try {
        return await fetchMe();
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null; // not signed in
        throw e;
      }
    },
    retry: false,
    staleTime: Infinity,
  });

  // Any API call answering 401 (sign-in expired) brings back the sign-in page.
  useEffect(() => {
    const out = () => queryClient.setQueryData(["me"], null);
    window.addEventListener(SIGNED_OUT_EVENT, out);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, out);
  }, [queryClient]);

  // Drop every cached answer except "me" (clearing "me" too would leave this page without the update).
  const dropData = () => queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" });
  const signedIn = (user: User) => {
    dropData(); // nothing from before the sign-in is kept
    queryClient.setQueryData(["me"], user);
  };
  const signOut = async () => {
    try {
      await logout();
    } finally {
      dropData();
      queryClient.setQueryData(["me"], null);
    }
  };

  // The link from the "forgot password" email works signed in or not.
  if (pathname === "/reset-password") return <ResetPasswordPage onDone={() => navigate("/", { replace: true })} />;

  if (me.isLoading) {
    return <p className="m-0 p-10 text-sm text-muted">Loading…</p>;
  }
  if (me.isError) {
    return (
      <p role="alert" className="m-10 p-4 rounded-lg bg-[#FEF3F2] border border-[#FECDCA] text-[#B42318] text-sm">
        Could not reach the server: {me.error instanceof Error ? me.error.message : String(me.error)}. Is the backend running?
      </p>
    );
  }
  if (!me.data) return <LoginPage onSignedIn={signedIn} />;

  return (
    <div className="min-h-screen bg-canvas text-ink flex flex-wrap items-stretch">
      <Sidebar user={me.data} onSignOut={signOut} />
      <main className="flex-[999_1_560px] min-w-0 box-border px-10 pt-8 pb-12">
        <div className={`${wide ? "max-w-[1440px]" : "max-w-[1040px]"} mx-auto flex flex-col gap-6`}>
          {me.data.is_admin ? (
            // admins only: notification bell at the top right of every page
            <div className="flex justify-end -mt-4 -mb-4">
              <NotificationBell />
            </div>
          ) : null}
          <Routes>
            <Route path="/" element={<Dashboard user={me.data} />} />
            <Route path="/command-center" element={<CommandCenter />} />
            <Route path="/jobs" element={<Jobs />} />
            <Route path="/jobs/:id" element={<JobDetailPage />} />
            <Route path="/targets" element={<Targets />} />
            <Route path="/opportunities" element={<Opportunities user={me.data} />} />
            <Route path="/requirements" element={<Requirements user={me.data} />} />
            <Route path="/outlook" element={<Outlook />} />
            <Route path="/sources" element={me.data.is_admin ? <Sources /> : <AdminOnly />} />
            <Route
              path="/admin/users"
              element={me.data.is_admin ? <AdminUsers me={me.data} /> : <AdminOnly />}
            />
            <Route path="/admin/reports" element={me.data.is_admin ? <Reports /> : <AdminOnly />} />
            <Route path="/admin/quality" element={<Navigate to="/admin/reports?tab=scorecard" replace />} />
            <Route path="/admin/companies" element={me.data.is_admin ? <Companies /> : <AdminOnly />} />
            <Route path="/admin/audit" element={me.data.is_admin ? <AuditLog /> : <AdminOnly />} />
            <Route path="/admin/agents" element={me.data.is_admin ? <AgentsHealth /> : <AdminOnly />} />
            <Route path="/admin/intel-reports" element={<Navigate to="/admin/reports?tab=developer" replace />} />
            <Route path="*" element={<p className="text-muted">Page not found.</p>} />
          </Routes>
        </div>
      </main>
    </div>
  );
}

function AdminOnly() {
  return <p className="m-0 p-4 rounded-lg bg-white border border-line text-sm text-muted">Only admins can open this page.</p>;
}
