import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { fetchJobs, fetchStats, fetchTargetSummary, type User } from "../api";
import { Card, Chip, ErrorBox, Loading, PageHeader, SectionTitle } from "../components/ui";
import { RankedBars, StatCard } from "../components/stats";
import { JOB_TYPE_LABELS, WORKPLACE_LABELS, locationText, timeAgo } from "../lib/format";

function greeting(): string {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

function QuickLink({ to, title, text, icon }: { to: string; title: string; text: string; icon: ReactNode }) {
  return (
    <Link
      to={to}
      className="flex-[1_1_240px] min-w-0 no-underline bg-white border border-line rounded-xl p-5 flex gap-4 items-start text-ink hover:border-brand hover:shadow-[0_1px_3px_rgba(16,24,40,0.08)]"
    >
      <span aria-hidden="true" className="shrink-0 w-10 h-10 rounded-lg bg-brand-soft text-brand flex items-center justify-center">{icon}</span>
      <span className="flex flex-col gap-1 min-w-0">
        <span className="font-semibold text-[15px]">{title}</span>
        <span className="text-sm text-muted">{text}</span>
      </span>
    </Link>
  );
}

/** What a signed-in member (not an admin) sees first: fresh jobs and who is hiring. Read-only. */
export default function UserDashboard({ user }: { user: User }) {
  const stats = useQuery({ queryKey: ["stats"], queryFn: fetchStats });
  const targets = useQuery({ queryKey: ["target-summary"], queryFn: fetchTargetSummary });
  const latest = useQuery({ queryKey: ["jobs", "dash-latest"], queryFn: () => fetchJobs({ postedDays: 1, page: 1, pageSize: 6 }) });
  const remote = useQuery({ queryKey: ["jobs", "dash-remote"], queryFn: () => fetchJobs({ remote: true, page: 1, pageSize: 1 }) });
  const contract = useQuery({
    queryKey: ["jobs", "dash-contract"],
    queryFn: () => fetchJobs({ jobTypes: ["contract", "contract_to_hire"], page: 1, pageSize: 1 }),
  });

  const first = (user.name || user.email.split("@")[0]).split(/\s+/)[0];
  const s = stats.data;

  return (
    <>
      <PageHeader title={`${greeting()}, ${first}`} subtitle="Here is what is new in the job market today." />

      {stats.isError ? <ErrorBox error={stats.error} /> : null}
      {stats.isLoading ? <Loading /> : null}

      {s ? (
        <section aria-label="Key numbers" className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-4">
          <StatCard label="New today" value={latest.data?.total ?? "—"} hint="jobs posted in the last 24 hours" />
          <StatCard label="Open jobs" value={s.total_jobs} hint={`at ${s.unique_companies} companies`} />
          <StatCard label="Remote jobs" value={remote.data?.total ?? "—"} hint="work from anywhere they allow" />
          <StatCard label="Contract roles" value={contract.data?.total ?? "—"} hint="contract and contract-to-hire" />
        </section>
      ) : null}

      <div className="flex flex-wrap gap-4">
        <QuickLink
          to="/jobs"
          title="Browse jobs"
          text="Search by title, country, remote and job type."
          icon={(
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <rect x="3" y="7" width="18" height="13" rx="2" /><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
            </svg>
          )}
        />
        <QuickLink
          to="/targets"
          title="Target companies"
          text={targets.data ? `${targets.data.hiring_7d} of ${targets.data.total} are hiring this week.` : "Companies we follow and their open roles."}
          icon={(
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="12" cy="12" r="9" /><circle cx="12" cy="12" r="5" /><circle cx="12" cy="12" r="1" />
            </svg>
          )}
        />
      </div>

      <Card className="flex flex-col gap-4">
        <div className="flex items-baseline justify-between gap-3">
          <SectionTitle>Latest jobs</SectionTitle>
          <Link to="/jobs" className="text-sm font-semibold text-brand no-underline hover:underline">See all jobs →</Link>
        </div>
        {latest.isLoading ? <Loading /> : null}
        {latest.isError ? <ErrorBox error={latest.error} /> : null}
        {latest.data && latest.data.items.length === 0 ? (
          <p className="m-0 text-sm text-muted">No new jobs in the last 24 hours yet. Check back soon.</p>
        ) : null}
        {latest.data && latest.data.items.length > 0 ? (
          <ul className="m-0 p-0 list-none flex flex-col">
            {latest.data.items.map((job) => (
              <li key={job.id} className="border-t border-line-soft first:border-t-0">
                <Link to={`/jobs/${job.id}`} className="flex flex-wrap items-center gap-x-4 gap-y-1.5 py-3 no-underline text-ink hover:bg-canvas -mx-2 px-2 rounded-lg">
                  <span className="flex-[1_1_260px] min-w-0 flex flex-col gap-0.5">
                    <span className="font-semibold text-[15px] truncate">{job.title ?? "Untitled role"}</span>
                    <span className="text-sm text-muted truncate">
                      {job.company ?? "Unknown company"} · {locationText(job.location_raw, job.countries_allowed)}
                    </span>
                  </span>
                  <span className="flex flex-wrap gap-1.5 items-center">
                    {job.workplace_type ? <Chip tone="brand">{WORKPLACE_LABELS[job.workplace_type]}</Chip> : null}
                    {job.job_type ? <Chip>{JOB_TYPE_LABELS[job.job_type] ?? job.job_type}</Chip> : null}
                    <span className="text-xs text-muted min-w-[72px] text-right">{timeAgo(job.posted_at)}</span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        ) : null}
      </Card>

      {s ? (
        <div className="flex flex-wrap gap-4">
          <Card className="flex-[1_1_380px] min-w-0 flex flex-col gap-4">
            <SectionTitle>Top hiring companies</SectionTitle>
            <RankedBars items={s.top_companies} emptyText="No company data yet." />
          </Card>
          <Card className="flex-[1_1_380px] min-w-0 flex flex-col gap-4">
            <SectionTitle>Top locations</SectionTitle>
            <RankedBars items={s.top_locations} emptyText="No location data yet." />
          </Card>
        </div>
      ) : null}
    </>
  );
}
