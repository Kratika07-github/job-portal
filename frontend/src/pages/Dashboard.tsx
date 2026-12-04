import { useQuery } from "@tanstack/react-query";

import { fetchAdminUsers, fetchRequirementSummary, fetchStats, fetchTargetSummary, type User } from "../api";
import FetchButton from "../components/FetchButton";
import { RankedBars, StatCard } from "../components/stats";
import { Card, ErrorBox, Loading, PageHeader, SectionTitle, StatusPill } from "../components/ui";
import { useSync } from "../hooks/useSync";
import { formatDateTime } from "../lib/format";
import UserDashboard from "./UserDashboard";

const FIELD_LABELS: Record<string, string> = {
  company: "Company",
  location: "Location",
  countries: "Countries",
  employment: "Employment",
  salary: "Salary",
  tags: "Tags",
  description: "Description",
  apply_url: "Apply URL",
  posted: "Posted",
};

function cellClass(v: number): string {
  if (v >= 90) return "bg-brand-soft text-brand-dark";
  if (v >= 50) return "bg-[#F2F4F7] text-body";
  return "bg-[#FEF3E7] text-[#9A3412]";
}

/** Admins get the full operations view; everyone else gets the job-seeker view. */
export default function Dashboard({ user }: { user: User }) {
  return user.is_admin ? <AdminDashboard /> : <UserDashboard user={user} />;
}

const WEEK = 7 * 24 * 3_600_000;

function AdminDashboard() {
  const stats = useQuery({ queryKey: ["stats"], queryFn: fetchStats });
  const users = useQuery({ queryKey: ["admin-users"], queryFn: fetchAdminUsers });
  const targets = useQuery({ queryKey: ["target-summary"], queryFn: fetchTargetSummary });
  const reqs = useQuery({ queryKey: ["requirement-summary"], queryFn: fetchRequirementSummary });
  const rq = reqs.data;
  const { sources, running, start, startError } = useSync();

  const s = stats.data;
  const maxBySource = Math.max(1, ...(s?.by_source.map((b) => b.count) ?? [1]));
  const fieldKeys = Object.keys(FIELD_LABELS);

  return (
    <>
      <PageHeader
        title="Admin dashboard"
        subtitle={s ? `Last sync: ${formatDateTime(s.last_sync_at)}` : "Overview of collected jobs"}
        action={<FetchButton running={running} onClick={start} />}
      />

      {running ? (
        <div role="status" className="px-4 py-3 rounded-lg bg-brand-soft border border-[#C7D7FE] text-brand-dark text-sm">
          Fetching jobs from all sources. This takes 1–3 minutes; numbers refresh when it finishes.
        </div>
      ) : null}
      {startError ? <ErrorBox error={startError} /> : null}
      {stats.isError ? <ErrorBox error={stats.error} /> : null}
      {stats.isLoading ? <Loading /> : null}

      {s && s.total_jobs === 0 ? (
        <Card>
          <p className="m-0 text-sm text-muted">No jobs yet. Click “Fetch latest jobs” to load the first batch.</p>
        </Card>
      ) : null}

      {s && s.total_jobs > 0 ? (
        <>
          <section aria-label="Key numbers" className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-4">
            <StatCard label="Total jobs" value={s.total_jobs} hint="each job once, copies hidden" />
            <StatCard label="Unique companies" value={s.unique_companies} hint="input for ATS discovery" />
            <StatCard label="Active sources" value={s.active_sources} hint="enabled in the registry" />
            <StatCard label="Copies hidden" value={s.cross_source_duplicates} hint="same job posted on another site" />
          </section>

          <section aria-label="Buyer requirements" className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-4">
            <StatCard
              label="Buyer-confirmed openings"
              value={rq ? rq.buyer_confirmed.positions_known : "—"}
              hint={
                rq
                  ? `${rq.buyer_confirmed.requirements} confirmed requirements${rq.buyer_confirmed.positions_unknown ? `, ${rq.buyer_confirmed.positions_unknown} without a number` : ""}`
                  : "from confirmed requirements"
              }
            />
            <StatCard label="Requirements to review" value={rq?.pending_review ?? "—"} hint="added by sales, waiting for an admin" />
            <StatCard label="Confirmed this month" value={rq?.confirmed_this_month ?? "—"} hint="requirements an admin confirmed" />
            <StatCard label="Filled" value={rq?.filled.requirements ?? "—"} hint={rq ? `${rq.filled.positions} positions` : "requirements"} />
          </section>

          <section aria-label="Users and targets" className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-4">
            <StatCard label="Users" value={users.data?.length ?? "—"} hint={`${users.data?.filter((u) => u.is_admin).length ?? 0} admins`} />
            <StatCard
              label="Active this week"
              value={users.data?.filter((u) => u.last_seen_at && Date.now() - new Date(u.last_seen_at).getTime() < WEEK).length ?? "—"}
              hint="users seen in the last 7 days"
            />
            <StatCard label="Targets hiring" value={targets.data ? `${targets.data.hiring_7d} / ${targets.data.total}` : "—"} hint="with a job in the last 7 days" />
            <StatCard label="Target jobs (7 days)" value={targets.data?.jobs_7d ?? "—"} hint="posted by target companies" />
          </section>

          <div className="flex flex-wrap gap-4">
            <Card className="flex-[1_1_380px] min-w-0 flex flex-col gap-5">
              <SectionTitle>Jobs by source</SectionTitle>
              <div className="flex flex-col gap-4">
                {s.by_source.map((b) => (
                  <div key={b.source} className="flex flex-col gap-1.5">
                    <div className="flex justify-between text-sm">
                      <span className="font-medium">{b.display_name}</span>
                      <span className="text-muted">{b.count} jobs</span>
                    </div>
                    <div className="h-2.5 rounded-full bg-line-soft overflow-hidden">
                      <div className="h-full rounded-full bg-brand" style={{ width: `${Math.round((b.count / maxBySource) * 100)}%` }} />
                    </div>
                  </div>
                ))}
              </div>
            </Card>

            <Card className="flex-[1_1_380px] min-w-0 flex flex-col gap-4">
              <SectionTitle>Source sync status</SectionTitle>
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-sm">
                  <thead>
                    <tr className="text-left text-muted text-xs uppercase tracking-wide">
                      <th scope="col" className="py-2 pr-2 font-semibold">Source</th>
                      <th scope="col" className="p-2 font-semibold">Last sync</th>
                      <th scope="col" className="p-2 font-semibold">New jobs</th>
                      <th scope="col" className="py-2 pl-2 font-semibold">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sources.data?.sources.map((src) => (
                      <tr key={src.name} className="border-t border-line-soft">
                        <td className="py-3 pr-2 font-medium">{src.display_name}</td>
                        <td className="p-2 text-muted">{formatDateTime(src.last_sync_at)}</td>
                        <td className="p-2" title={`Last run: ${src.last_new_jobs ?? 0} new of ${src.last_job_count ?? 0} seen`}>
                          {src.last_new_jobs ?? "—"}
                        </td>
                        <td className="py-3 pl-2"><StatusPill status={src.status} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>

          <Card className="flex flex-col gap-4">
            <div className="flex flex-col gap-1">
              <SectionTitle>Field completeness by source</SectionTitle>
              <p className="m-0 text-sm text-muted">Share of jobs where each field is filled. Orange = under 50%.</p>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] border-collapse text-sm">
                <thead>
                  <tr className="text-muted text-xs uppercase tracking-wide">
                    <th scope="col" className="py-2 pr-2 text-left font-semibold">Source</th>
                    {fieldKeys.map((k) => (
                      <th key={k} scope="col" className="p-2 text-center font-semibold">{FIELD_LABELS[k]}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {s.completeness.map((row) => (
                    <tr key={row.source} className="border-t border-line-soft">
                      <th scope="row" className="py-2.5 pr-2 text-left font-medium">{row.display_name}</th>
                      {fieldKeys.map((k) => {
                        const v = row.fields[k] ?? 0;
                        return (
                          <td key={k} className="px-1 py-1.5 text-center">
                            <span className={`inline-block min-w-[52px] px-2 py-1 rounded-md font-medium ${cellClass(v)}`}>{v}%</span>
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <div className="flex flex-wrap gap-4">
            <Card className="flex-[1_1_380px] min-w-0 flex flex-col gap-4">
              <SectionTitle>Top locations</SectionTitle>
              <RankedBars items={s.top_locations} emptyText="No location data yet." />
            </Card>
            <Card className="flex-[1_1_380px] min-w-0 flex flex-col gap-4">
              <SectionTitle>Top hiring companies</SectionTitle>
              <RankedBars items={s.top_companies} emptyText="No company data yet." />
            </Card>
          </div>
        </>
      ) : null}
    </>
  );
}
