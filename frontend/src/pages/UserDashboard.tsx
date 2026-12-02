import { useQuery } from "@tanstack/react-query";

import { fetchDemandStats, fetchIntelFacets, fetchJobs, fetchStats, type User } from "../api";
import { ButtonLink, ErrorState, StatCard } from "../components/kit";
import { formatDateTime } from "../lib/format";
import {
  BestFitJobsCard, EligibilityMixCard, HiringCompaniesCard, MomentumCard, SalesFunnelCard, TopOpportunitiesCard, WeeklyOpeningsCard,
} from "./dashboard/widgets";

function greeting(): string {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

const OPEN = ["detected", "corroborated", "prioritized", "buyer_qualification", "nurture"];

/** Headline numbers shared by both dashboards. Every value comes from an API; "—" when it is not available. */
export function KpiRow() {
  const stats = useQuery({ queryKey: ["stats"], queryFn: fetchStats });
  const today = useQuery({ queryKey: ["jobs", "dash-today"], queryFn: () => fetchJobs({ postedDays: 1, page: 1, pageSize: 1 }) });
  const facets = useQuery({ queryKey: ["intel-facets"], queryFn: fetchIntelFacets, staleTime: 10 * 60_000, retry: false });
  const demand = useQuery({ queryKey: ["demand-stats"], queryFn: fetchDemandStats });
  const elig = facets.data?.eligibility;
  const good = elig ? elig.filter((e) => e.name === "Eligible" || e.name === "Likely").reduce((a, b) => a + b.count, 0) : null;
  const assessed = elig ? elig.reduce((a, b) => a + b.count, 0) : 0;
  const byStatus = demand.data?.triggers_by_status;
  const open = byStatus ? OPEN.reduce((a, s) => a + (byStatus[s] ?? 0), 0) : null;
  return (
    <>
      {stats.isError ? <ErrorState error={stats.error} onRetry={() => stats.refetch()} /> : null}
      <section aria-label="Key numbers" className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <StatCard tone="dark" icon="briefcase" label="Open jobs" loading={stats.isLoading}
          value={stats.data?.total_jobs.toLocaleString() ?? "—"}
          hint={stats.data ? `at ${stats.data.unique_companies.toLocaleString()} companies · synced ${formatDateTime(stats.data.last_sync_at)}` : undefined} />
        <StatCard icon="clock" label="New in the last 24 hours" loading={today.isLoading} to="/jobs?posted=1"
          value={today.data?.total.toLocaleString() ?? "—"} hint="posted since yesterday" />
        <StatCard icon="globe" label="Eligible or Likely from India" loading={facets.isLoading} to="/jobs?eligibility=Eligible%2CLikely"
          value={good != null ? good.toLocaleString() : "—"} hint={assessed ? `${Math.round(((good ?? 0) / assessed) * 100)}% of ${assessed.toLocaleString()} assessed jobs` : "Agent 3 assessment"} />
        <StatCard icon="trend" label="Open opportunities" loading={demand.isLoading} to="/opportunities"
          value={open != null ? open.toLocaleString() : "—"} hint={byStatus ? `${byStatus.prioritized ?? 0} prioritized · ${byStatus.buyer_qualification ?? 0} in buyer qualification` : undefined} />
      </section>
    </>
  );
}

/** Member dashboard: what is new and worth pursuing today (sales / delivery workflow). */
export default function UserDashboard({ user, embedded = false }: { user: User; embedded?: boolean }) {
  const first = (user.name || user.email.split("@")[0]).split(/\s+/)[0];
  return (
    <>
      {embedded ? null : (
        <section className="relative overflow-hidden rounded-3xl bg-forest text-white px-6 sm:px-8 py-7 flex flex-wrap items-end justify-between gap-4">
          <span aria-hidden="true" className="absolute -right-16 -top-20 w-72 h-72 rounded-full bg-forest-3/60" />
          <div className="relative flex flex-col gap-1">
            <span className="text-sm text-on-forest">{greeting()},</span>
            <h1 className="m-0 text-[28px] sm:text-[32px] font-bold tracking-tight">{first}</h1>
            <p className="m-0 text-sm text-on-forest-muted">Here is what is new and worth pursuing today.</p>
          </div>
          <div className="relative flex flex-wrap gap-2">
            <ButtonLink to="/jobs?eligibility=Eligible%2CLikely" variant="lime" icon="search">Find deliverable jobs</ButtonLink>
            <ButtonLink to="/opportunities" variant="secondary" icon="trend">Open pipeline</ButtonLink>
          </div>
        </section>
      )}
      <KpiRow />
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        <div className="xl:col-span-2"><WeeklyOpeningsCard /></div>
        <EligibilityMixCard />
      </div>
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4 items-start">
        <div className="xl:col-span-2"><BestFitJobsCard /></div>
        <TopOpportunitiesCard />
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 items-start">
        <HiringCompaniesCard />
        <MomentumCard />
        <SalesFunnelCard />
      </div>
    </>
  );
}
