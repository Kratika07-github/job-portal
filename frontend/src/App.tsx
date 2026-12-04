import { useEffect } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, fetchMe, logout, SIGNED_OUT_EVENT, type User } from "./api";

import AppShell, { RequireAdmin } from "./layout/AppShell";
import Profile from "./pages/Profile";
import RecruiterProfile from "./pages/RecruiterProfile";
import { ErrorState } from "./components/kit";
import Dashboard from "./pages/Dashboard";
import JobDetailPage from "./pages/JobDetail";
import Jobs from "./pages/Jobs";
import LoginPage from "./pages/Login";
import Opportunities from "./pages/Opportunities";
import Outlook from "./pages/Outlook";
import AdminUsers from "./pages/AdminUsers";
import CompanyDetail from "./pages/CompanyDetail";
import ResetPasswordPage from "./pages/ResetPassword";
import SavedJobs from "./pages/SavedJobs";
import Sources from "./pages/Sources";
import Targets from "./pages/Targets";
import CommandCenter from "./pages/CommandCenter";
import Requirements from "./pages/Requirements";
import Companies from "./pages/Companies";
import AgentsHealth from "./pages/AgentsHealth";
import Reports from "./pages/Reports";
import AuditLog from "./pages/AuditLog";

export default function App() {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const wide = ["/", "/jobs", "/opportunities", "/command-center", "/requirements"].includes(pathname); // list + detail views need the room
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
    navigate("/", { replace: true }); // every sign-in (admin or member) lands on the dashboard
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
    return (
      <div role="status" className="min-h-screen flex items-center justify-center gap-3 bg-canvas text-muted text-sm">
        <span aria-hidden="true" className="w-3 h-3 rounded-[4px] bg-brand animate-pulse" />
        Loading Ziventra…
      </div>
    );
  }
  if (me.isError) {
    return (
      <div className="min-h-screen bg-canvas flex items-center justify-center p-6">
        <div className="max-w-[560px] w-full"><ErrorState error={me.error} onRetry={() => me.refetch()} /></div>
      </div>
    );
  }
  if (!me.data) return <LoginPage onSignedIn={signedIn} />;

  const user = me.data;
  return (
    <AppShell user={user} onSignOut={signOut} wide={wide}>
      <Routes>
        <Route path="/" element={<Dashboard user={user} />} />
        <Route path="/jobs" element={<Jobs />} />
        <Route path="/jobs/:id" element={<JobDetailPage />} />
        <Route path="/saved" element={<SavedJobs />} />
        <Route path="/profile" element={<Profile user={user} onSignOut={signOut} />} />
        <Route path="/recruiters/:targetId/:contactId" element={<RecruiterProfile />} />
        <Route path="/targets" element={<Targets />} />
        <Route path="/companies/:id" element={<CompanyDetail />} />
        <Route path="/opportunities" element={<Opportunities user={user} />} />
        <Route path="/outlook" element={<Outlook />} />
        <Route path="/command-center" element={<CommandCenter />} />
        <Route path="/requirements" element={<Requirements user={user} />} />
        <Route path="/sources" element={<RequireAdmin user={user}><Sources /></RequireAdmin>} />
        <Route path="/admin/users" element={<RequireAdmin user={user}><AdminUsers me={user} /></RequireAdmin>} />
        <Route path="/admin/reports" element={<RequireAdmin user={user}><Reports /></RequireAdmin>} />
        <Route path="/admin/intel-reports" element={<Navigate to="/admin/reports?tab=developer" replace />} />
        <Route path="/admin/companies" element={<RequireAdmin user={user}><Companies /></RequireAdmin>} />
        <Route path="/admin/agents" element={<RequireAdmin user={user}><AgentsHealth /></RequireAdmin>} />
        <Route path="/admin/quality" element={<Navigate to="/admin/reports?tab=scorecard" replace />} />
        <Route path="/admin/audit" element={<RequireAdmin user={user}><AuditLog /></RequireAdmin>} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </AppShell>
  );
}

function NotFound() {
  return (
    <div className="bg-white border border-line rounded-2xl p-8 flex flex-col items-start gap-2">
      <h1 className="m-0 text-xl font-bold">Page not found</h1>
      <p className="m-0 text-sm text-muted">The address may be wrong or the page has moved.</p>
      <a href="/" className="text-sm font-semibold text-brand no-underline hover:underline">Back to dashboard</a>
    </div>
  );
}
