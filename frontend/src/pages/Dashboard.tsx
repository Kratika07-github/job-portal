import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import {
  fetchAdminUsers, fetchDemandStats, fetchEvents, fetchIntelReports, fetchIntelStats, fetchNotifications, fetchSourceHealth, type User,
} from "../api";
import {
  Badge, Banner, Button, Card, CardHeader, EmptyState, ErrorState, LoadingRows, PageHeader, SectionLink, Segmented, StatCard, tdCls, thCls,
} from "../components/kit";
import { StatusPill } from "../components/ui";
import { useSync } from "../hooks/useSync";
import { formatDateTime, timeAgo } from "../lib/format";
import { OPP_STATUS } from "../lib/labels";
import UserDashboard from "./UserDashboard";

/** Admins get the platform view (with the market view one tab away); members get the member dashboard. */
export default function Dashboard({ user }: { user: User }) {
  return user.is_admin ? <AdminDashboard user={user} /> : <UserDashboard user={user} />;
}

const WEEK = 7 * 24 * 3_600_000;
const within = (iso: string | null, ms: number) => Boolean(iso && Date.now() - new Date(iso).getTime() < ms);

function AdminDashboard({ user }: { user: User }) {
  const [tab, setTab] = useState<"platform" | "market">("platform");
  const { sources, running, start, startError } = useSync();
  return (
    <>
      <PageHeader
        eyebrow="Admin"
        title="Platform overview"
        subtitle="Data collection, AI processing, users and pipeline health"
        actions={(
          <>
            <Segmented label="Dashboard view" value={tab} onChange={setTab} options={[{ value: "platform", label: "Platform" }, { value: "market", label: "Market & pipeline" }]} />
            <Button variant="primary" icon="refresh" onClick={start} disabled={running} className={running ? "[&>svg]:animate-spin" : ""}>
              {running ? "Fetching…" : "Fetch latest jobs"}
            </Button>
          </>
        )}
      />
      {running ? <Banner tone="brand" icon="refresh">Fetching jobs from all sources. This takes a few minutes; numbers refresh when it finishes.</Banner> : null}
      {startError ? <ErrorState error={startError} /> : null}

      {tab === "market" ? <UserDashboard user={user} embedded /> : <Platform sources={sources} />}
    </>
  );
}

function Platform({ sources }: { sources: ReturnType<typeof useSync>["sources"] }) {
  const users = useQuery({ queryKey: ["admin-users"], queryFn: fetchAdminUsers });
  const health = useQuery({ queryKey: ["source-health"], queryFn: fetchSourceHealth, refetchInterval: 60_000 });
  const events = useQuery({ queryKey: ["events", 24], queryFn: () => fetchEvents(24, 1) });
  const intel = useQuery({ queryKey: ["intel-stats"], queryFn: fetchIntelStats, retry: false });

  const list = sources.data?.sources ?? [];
  const ok = list.filter((s) => s.status === "ok").length;
  const u = users.data ?? [];
  const counts = events.data?.counts;

  return (
    <>
      <section aria-label="Platform numbers" className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <StatCard tone="dark" icon="database" label="Sources healthy" loading={sources.isLoading} to="/sources"
          value={list.length ? `${ok} / ${list.length}` : "—"}
          hint={health.data ? `${health.data.counts.critical} critical · ${health.data.counts.warning} warnings` : "from the source registry"} />
        <StatCard icon="activity" label="Jobs discovered, last 24 h" loading={events.isLoading}
          value={counts ? counts["job.discovered"].toLocaleString() : "—"}
          hint={counts ? `${counts["job.changed"].toLocaleString()} changed · ${counts["source.sync.completed"]} source syncs` : "job events"} />
        <StatCard icon="spark" label="AI coverage" loading={intel.isLoading}
          value={intel.data ? `${intel.data.coverage_pct}%` : "—"}
          hint={intel.data ? `${intel.data.with_intel.toLocaleString()} of ${intel.data.total_jobs.toLocaleString()} jobs labelled · ${intel.data.rules_version}` : "Agent 2 labels"} />
        <StatCard icon="users" label="Users" loading={users.isLoading} to="/admin/users"
          value={users.data ? u.length.toLocaleString() : "—"}
          hint={users.data ? `${u.filter((x) => within(x.last_seen_at ?? x.last_login_at, WEEK)).length} active this week · ${u.filter((x) => within(x.created_at, WEEK)).length} new` : undefined} />
      </section>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4 items-start">
        <Card className="xl:col-span-2 flex flex-col gap-4">
          <CardHeader title="Source problems" subtitle="Checked every minute" action={<SectionLink to="/sources">Sources</SectionLink>} />
          {health.isLoading ? <LoadingRows rows={3} /> : null}
          {health.isError ? <ErrorState error={health.error} compact /> : null}
          {health.data && health.data.problems.length === 0 ? <Banner tone="success" icon="check">All sources are healthy.</Banner> : null}
          <ul className="m-0 p-0 list-none flex flex-col gap-2">
            {health.data?.problems.slice(0, 6).map((p, i) => (
              <li key={i} className="flex items-start gap-3 p-3 rounded-xl border border-line">
                <Badge tone={p.level === "critical" ? "danger" : p.level === "warning" ? "warning" : "info"} dot>{p.level}</Badge>
                <span className="flex-1 min-w-0 text-sm">
                  <strong className="text-ink">{p.display_name}</strong> <span className="text-body">{p.message}</span>
                </span>
                <span className="text-xs text-muted whitespace-nowrap">{p.since ? timeAgo(p.since) : ""}</span>
              </li>
            ))}
          </ul>
        </Card>
        <OpportunityStatusCard />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4 items-start">
        <Card padded={false} className="xl:col-span-2 overflow-hidden">
          <div className="p-5 sm:p-6 pb-3"><CardHeader title="Source sync status" subtitle="Last run of each source" action={<SectionLink to="/sources">Manage</SectionLink>} /></div>
          {sources.isError ? <div className="px-6 pb-6"><ErrorState error={sources.error} compact /></div> : null}
          {sources.isLoading ? <div className="px-6 pb-6"><LoadingRows rows={5} /></div> : null}
          {list.length ? (
            <div className="relative overflow-x-auto">
              <table className="w-full min-w-[560px] border-collapse text-sm">
                <thead><tr>
                  <th scope="col" className={thCls}>Source</th><th scope="col" className={thCls}>Last sync</th>
                  <th scope="col" className={`${thCls} text-right`}>New jobs</th><th scope="col" className={thCls}>Status</th>
                </tr></thead>
                <tbody>
                  {[...list].sort((a, b) => (a.status === "failed" ? -1 : 0) - (b.status === "failed" ? -1 : 0)).slice(0, 8).map((s) => (
                    <tr key={s.name}>
                      <td className={`${tdCls} font-semibold`}>{s.display_name}</td>
                      <td className={`${tdCls} text-muted`}>{formatDateTime(s.last_sync_at)}</td>
                      <td className={`${tdCls} text-right tnum`}>{s.last_new_jobs ?? "—"}</td>
                      <td className={tdCls}><StatusPill status={s.status} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </Card>
        <RecentUsersCard users={users} />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 items-start">
        <NotificationsCard />
        <IntelReportCard />
      </div>
    </>
  );
}

function OpportunityStatusCard() {
  const q = useQuery({ queryKey: ["demand-stats"], queryFn: fetchDemandStats });
  const by = q.data?.triggers_by_status ?? {};
  const keys = ["detected", "corroborated", "prioritized", "buyer_qualification", "nurture", "confirmed", "rejected"];
  const max = Math.max(1, ...keys.map((k) => by[k] ?? 0));
  return (
    <Card className="flex flex-col gap-4">
      <CardHeader title="Opportunity pipeline" subtitle={q.data ? `${q.data.companies.toLocaleString()} companies tracked · ${q.data.snapshot_days} days of history` : "Agent 4"} action={<SectionLink to="/opportunities">Open</SectionLink>} />
      {q.isLoading ? <LoadingRows rows={5} /> : null}
      {q.isError ? <ErrorState error={q.error} compact /> : null}
      {q.data ? (
        <ul className="m-0 p-0 list-none flex flex-col gap-2.5">
          {keys.map((k) => (
            <li key={k} className="grid grid-cols-[132px_1fr_36px] items-center gap-3 text-[13px]">
              <Badge tone={OPP_STATUS[k].tone}>{OPP_STATUS[k].label}</Badge>
              <span className="h-2 rounded-full bg-line-soft overflow-hidden"><span className="block h-full rounded-full bg-brand" style={{ width: `${((by[k] ?? 0) / max) * 100}%` }} /></span>
              <span className="text-right font-bold tnum">{by[k] ?? 0}</span>
            </li>
          ))}
          {q.data.triggers_excluded ? <li className="text-xs text-muted">{q.data.triggers_excluded} excluded (not counted)</li> : null}
        </ul>
      ) : null}
    </Card>
  );
}

function RecentUsersCard({ users }: { users: ReturnType<typeof useQuery<Awaited<ReturnType<typeof fetchAdminUsers>>>> }) {
  const recent = [...(users.data ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 6);
  return (
    <Card padded={false}>
      <div className="p-5 sm:p-6 pb-3"><CardHeader title="Newest users" action={<SectionLink to="/admin/users">All users</SectionLink>} /></div>
      {users.isLoading ? <div className="px-6 pb-6"><LoadingRows rows={4} /></div> : null}
      {users.isError ? <div className="px-6 pb-6"><ErrorState error={users.error} compact /></div> : null}
      <ul className="m-0 p-0 list-none">
        {recent.map((u) => (
          <li key={u.id} className="flex items-center gap-3 px-5 sm:px-6 py-3 border-t border-line-soft">
            <span aria-hidden="true" className="w-9 h-9 rounded-full bg-brand-soft text-brand-dark flex items-center justify-center text-xs font-bold">
              {(u.name || u.email).slice(0, 2).toUpperCase()}
            </span>
            <span className="flex-1 min-w-0">
              <span className="block text-sm font-semibold truncate">{u.name || u.email.split("@")[0]}{u.is_admin ? <Badge tone="dark" className="ml-2">Admin</Badge> : null}</span>
              <span className="block text-xs text-muted truncate">Joined {timeAgo(u.created_at).toLowerCase()}</span>
            </span>
            <span className="text-xs text-muted text-right">{u.last_seen_at ? `Seen ${timeAgo(u.last_seen_at).toLowerCase()}` : "Never signed in"}</span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function NotificationsCard() {
  const q = useQuery({ queryKey: ["notifications"], queryFn: fetchNotifications });
  const items = q.data?.items.slice(0, 6) ?? [];
  return (
    <Card padded={false}>
      <div className="p-5 sm:p-6 pb-3"><CardHeader title="Latest alerts" subtitle={q.data ? `${q.data.unread} unread` : undefined} /></div>
      {q.isLoading ? <div className="px-6 pb-6"><LoadingRows rows={4} /></div> : null}
      {q.isError ? <div className="px-6 pb-6"><ErrorState error={q.error} compact /></div> : null}
      {q.data && items.length === 0 ? <EmptyState icon="bell" title="No alerts" /> : null}
      <ul className="m-0 p-0 list-none">
        {items.map((n) => (
          <li key={n.id} className="border-t border-line-soft">
            {n.link ? (
              <Link to={n.link} className="flex items-start gap-3 px-5 sm:px-6 py-3 no-underline text-ink hover:bg-hover">
                <AlertRow n={n} />
              </Link>
            ) : <div className="flex items-start gap-3 px-5 sm:px-6 py-3"><AlertRow n={n} /></div>}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function AlertRow({ n }: { n: { level: string; title: string; message: string; at: string; read: boolean } }) {
  return (
    <>
      <Badge tone={n.level === "critical" ? "danger" : n.level === "warning" ? "warning" : "info"} dot>{n.level}</Badge>
      <span className="flex-1 min-w-0">
        <span className={`block text-sm ${n.read ? "font-medium" : "font-bold"}`}>{n.title}</span>
        {n.message ? <span className="block text-xs text-muted truncate">{n.message}</span> : null}
      </span>
      <span className="text-xs text-muted whitespace-nowrap">{timeAgo(n.at)}</span>
    </>
  );
}

function IntelReportCard() {
  const q = useQuery({ queryKey: ["intel-reports"], queryFn: fetchIntelReports });
  const run = q.data?.items[0];
  const h = run?.headline;
  const metric = (label: string, v: number | null | undefined, pct = true) => ({ k: label, v: v == null ? "—" : pct ? `${v}%` : v.toLocaleString() });
  const rows = h ? [metric("Work model accuracy", h.work_model), metric("Engagement accuracy", h.engagement), metric("Tech / non-tech accuracy", h.is_tech), metric("Duplicate precision", h.dedup_precision), metric("New skills found", h.new_skills, false), metric("Unknown titles", h.unknown_titles, false)] : [];
  return (
    <Card className="flex flex-col gap-4">
      <CardHeader title="Latest AI quality report" subtitle={run ? `Week of ${run.week} · ${run.rules_version} · ${formatDateTime(run.at)}` : "Agent 2 weekly report"} action={<SectionLink to="/admin/intel-reports">Reports</SectionLink>} />
      {q.isLoading ? <LoadingRows rows={4} /> : null}
      {q.isError ? <ErrorState error={q.error} compact /> : null}
      {q.data && !run ? <p className="m-0 text-sm text-muted">No report has run yet.</p> : null}
      {rows.length ? (
        <dl className="m-0 grid grid-cols-2 sm:grid-cols-3 gap-px bg-line border border-line rounded-xl overflow-hidden">
          {rows.map((r) => (
            <div key={r.k} className="bg-white px-4 py-3">
              <dt className="text-xs font-semibold text-muted">{r.k}</dt>
              <dd className="m-0 mt-1 text-lg font-bold tnum">{r.v}</dd>
            </div>
          ))}
        </dl>
      ) : null}
    </Card>
  );
}
