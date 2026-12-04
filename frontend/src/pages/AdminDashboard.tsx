import { useState } from "react";
import { Link } from "react-router-dom";
import { useQueries, useQuery } from "@tanstack/react-query";

import {
  fetchAdminUsers, fetchDemandStats, fetchEvents, fetchIntelReports, fetchNotifications, fetchSourceHealth, type User,
} from "../api";
import { Button, ErrorState, Icon, LoadingRows } from "../components/kit";
import StopFetch from "../components/StopFetch";
import { useSync } from "../hooks/useSync";
import { formatDateTime, timeAgo } from "../lib/format";
import { OPP_STATUS } from "../lib/labels";
import { displayName } from "../lib/name";
import UserDashboard, { fmt, GreetingBand, Kpi, ListCard, OPP_PILL, Row } from "./UserDashboard";

/*
 * Admin dashboard, teal theme: one screen on desktop, same greeting band as the member dashboard.
 * 4 big platform numbers, the opportunity pipeline as number tiles, and 3 scrolling cards
 * (what needs attention, source sync, team). "Market & pipeline" shows the member dashboard.
 */

const DOT = " \u00B7 ";
const DASH = "\u2014";
const DAY = 24 * 3_600_000;
const WEEK = 7 * DAY;
const within = (iso: string | null | undefined, ms: number) => Boolean(iso && Date.now() - new Date(iso).getTime() < ms);

const PIPE = ["detected", "corroborated", "prioritized", "buyer_qualification", "nurture", "confirmed", "rejected"];
const LEVEL_STYLE: Record<string, string> = {
  critical: "bg-danger-soft text-danger",
  warning: "bg-warning-soft text-warning",
  info: "bg-info-soft text-info",
};
const SOURCE_STYLE: Record<string, string> = {
  ok: "bg-success-soft text-success",
  running: "bg-info-soft text-info",
  failed: "bg-danger-soft text-danger",
  never_run: "bg-unconfirmed-soft text-unconfirmed",
};
const SOURCE_LABEL: Record<string, string> = { ok: "OK", running: "Running", failed: "Failed", never_run: "Never run" };

function PipelineStrip() {
  const q = useQuery({ queryKey: ["demand-stats"], queryFn: fetchDemandStats });
  const by = q.data?.triggers_by_status ?? {};
  return (
    <section aria-labelledby="adm-pipe" className="bg-white border border-line rounded-2xl shadow-[var(--shadow-card)] px-4 sm:px-5 py-4 flex flex-col lg:flex-row lg:items-center gap-4 lg:gap-5">
      <div className="lg:w-[250px] shrink-0 flex items-center gap-3 lg:pr-5 lg:border-r lg:border-line">
        <span aria-hidden="true" className="w-11 h-11 shrink-0 rounded-xl bg-brand-soft text-brand flex items-center justify-center"><Icon name="zap" size={22} /></span>
        <span className="flex flex-col gap-0.5 min-w-0">
          <h2 id="adm-pipe" className="m-0 text-[16px] font-semibold text-ink">Opportunity Pipeline</h2>
          <span className="text-[13px] text-muted">{q.data ? `${fmt(q.data.companies)} companies${DOT}${q.data.snapshot_days} days of history` : "Agent 4"}</span>
        </span>
      </div>
      {q.isLoading ? <div className="flex-1"><LoadingRows rows={2} /></div> : null}
      {q.isError ? <div className="flex-1"><ErrorState error={q.error} compact /></div> : null}
      {q.data ? (
        <div className="flex-1 grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-7 gap-2.5">
          {PIPE.map((k) => {
            const [bg, fg] = (OPP_PILL[k] ?? "bg-unconfirmed-soft text-unconfirmed").split(" ");
            return (
              <Link key={k} to={`/opportunities?status=${k}`}
                className={`rounded-xl px-3.5 py-2.5 flex flex-col gap-0.5 no-underline text-ink min-w-0 transition-shadow hover:shadow-[var(--shadow-card-hover)] ${bg}`}>
                <span className={`flex items-center gap-1.5 text-[13px] font-semibold truncate ${fg}`}>
                  <span aria-hidden="true" className="w-2 h-2 rounded-full shrink-0 bg-current" />{OPP_STATUS[k]?.label ?? k}
                </span>
                <span className="text-[22px] font-bold tracking-[-0.02em] tnum">{fmt(by[k] ?? 0)}</span>
              </Link>
            );
          })}
        </div>
      ) : null}
    </section>
  );
}

type Attn = { key: string; level: string; title: string; sub: string; at: string | null; to: string };

function AttentionCard() {
  const health = useQuery({ queryKey: ["source-health"], queryFn: fetchSourceHealth, refetchInterval: 60_000 });
  const notes = useQuery({ queryKey: ["notifications"], queryFn: fetchNotifications });
  const rank = (l: string) => (l === "critical" ? 0 : l === "warning" ? 1 : 2);
  const items: Attn[] = [
    ...(health.data?.problems ?? []).map((p, i) => ({ key: `p${i}`, level: p.level, title: p.display_name, sub: p.message, at: p.since, to: "/sources" })),
    ...(notes.data?.items ?? []).filter((n) => !n.read).map((n) => ({ key: `n${n.id}`, level: n.level, title: n.title, sub: n.message, at: n.at, to: n.link ?? "/" })),
  ].sort((a, b) => rank(a.level) - rank(b.level));
  const empty = health.data && notes.data && !items.length ? "All sources are healthy and there are no unread alerts." : null;
  return (
    <ListCard title="Needs Attention" icon="alert" link="/sources" linkText={health.data ? `${health.data.counts.critical} critical${DOT}${health.data.counts.warning} warn` : "Sources"}
      loading={health.isLoading || notes.isLoading} error={health.isError ? health.error : null} empty={empty}
      items={items}
      row={(a) => (
        <Row key={a.key} to={a.to}
          mark={a.level === "critical" ? "!" : a.level === "warning" ? "?" : "i"}
          markCls={a.level === "critical" ? "bg-danger-soft text-danger" : a.level === "warning" ? "bg-warning-soft text-warning" : "bg-info-soft text-info"}
          name={a.title} sub={`${a.sub}${a.at ? `${DOT}${timeAgo(a.at)}` : ""}`}
          right={a.level} rightCls={LEVEL_STYLE[a.level] ?? "bg-unconfirmed-soft text-unconfirmed"} />
      )} />
  );
}

function SourcesCard({ sources }: { sources: ReturnType<typeof useSync>["sources"] }) {
  const order = (s: string) => (s === "failed" ? 0 : s === "running" ? 1 : s === "never_run" ? 3 : 2);
  const list = [...(sources.data?.sources ?? [])].sort((a, b) => order(a.status) - order(b.status));
  return (
    <ListCard title="Source Sync" icon="refresh" link="/sources" linkText={sources.data ? `All ${list.length}` : "Manage"}
      loading={sources.isLoading} error={sources.isError ? sources.error : null}
      empty={sources.data && !list.length ? "No sources set up yet." : null}
      items={list}
      row={(s) => (
        <Row key={s.name} to="/sources"
          mark={s.last_new_jobs != null ? (s.last_new_jobs > 999 ? "1k+" : String(s.last_new_jobs)) : DASH}
          markCls={s.status === "failed" ? "bg-danger-soft text-danger text-[11px]" : "bg-brand-soft text-brand text-[11px]"}
          name={s.display_name}
          sub={`${s.last_sync_at ? `synced ${formatDateTime(s.last_sync_at)}` : "never synced"}${s.last_new_jobs != null ? `${DOT}${s.last_new_jobs} new` : ""}${s.status === "failed" && s.last_error ? `${DOT}${s.last_error}` : ""}`}
          right={SOURCE_LABEL[s.status] ?? s.status} rightCls={SOURCE_STYLE[s.status] ?? "bg-unconfirmed-soft text-unconfirmed"} />
      )} />
  );
}

function TeamCard({ users }: { users: { data?: Awaited<ReturnType<typeof fetchAdminUsers>>; isLoading: boolean; isError: boolean; error: unknown } }) {
  const seen = (u: { last_seen_at: string | null; last_login_at: string | null }) => u.last_seen_at ?? u.last_login_at ?? "";
  const list = [...(users.data ?? [])].sort((a, b) => seen(b).localeCompare(seen(a)));
  return (
    <ListCard title="Team" icon="users" link="/admin/users" linkText="All users"
      loading={users.isLoading} error={users.isError ? users.error : null}
      empty={users.data && !list.length ? "No users yet." : null}
      items={list}
      row={(u) => {
        const s = seen(u);
        const active = within(s, WEEK);
        return (
          <Row key={u.id} to="/admin/users"
            mark={(u.name || u.email).split(/[\s@._-]+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase()}
            markCls={u.is_admin ? "bg-brand text-white" : "bg-brand-soft text-brand"}
            name={displayName(u)}
            sub={`${u.is_admin ? "Admin" : "Member"}${DOT}${s ? `seen ${timeAgo(s).toLowerCase()}` : "never signed in"}`}
            right={active ? "Active" : "Idle"} rightCls={active ? "bg-success-soft text-success" : "bg-unconfirmed-soft text-unconfirmed"} />
        );
      }} />
  );
}

/** Jobs discovered per day for the last 7 days (oldest first), from the event counts for 24 h, 48 h, ... 168 h. */
function useDailyDiscovered() {
  const qs = useQueries({
    queries: Array.from({ length: 7 }, (_, i) => ({
      queryKey: ["events", 24 * (i + 1)],
      queryFn: () => fetchEvents(24 * (i + 1), 1),
      staleTime: 10 * 60_000,
    })),
  });
  if (qs.some((q) => !q.data)) return null;
  const within = qs.map((q) => q.data!.counts["job.discovered"] ?? 0);
  return within.map((v, i) => (i === 0 ? v : Math.max(0, v - within[i - 1]))).reverse();
}

function Platform({ sources }: { sources: ReturnType<typeof useSync>["sources"] }) {
  const discovered = useDailyDiscovered();
  const users = useQuery({ queryKey: ["admin-users"], queryFn: fetchAdminUsers });
  const events = useQuery({ queryKey: ["events", 24], queryFn: () => fetchEvents(24, 1) });
  const reports = useQuery({ queryKey: ["intel-reports"], queryFn: fetchIntelReports, retry: false });
  const list = sources.data?.sources ?? [];
  const ok = list.filter((s) => s.status === "ok").length;
  const counts = events.data?.counts;
  const u = users.data ?? [];
  const run = reports.data?.items[0];
  const head = run?.headline;
  // only one report so far: draw the latest report's accuracy across its fields instead
  const fieldList: [string, number | null][] = head
    ? [["Work model", head.work_model], ["Engagement", head.engagement], ["Is tech", head.is_tech], ["Dedup", head.dedup_precision]]
    : [];
  const fields = fieldList.flatMap(([k, v]) => (v == null ? [] : [{ k, v }]));
  const perSource = list.map((x) => x.last_new_jobs ?? 0).filter((n) => n > 0).sort((a, b) => b - a).slice(0, 12);
  // one point per report that measured work model accuracy, oldest first
  const accuracy = (reports.data?.items ?? []).map((r) => r.headline?.work_model).filter((v): v is number => v != null).slice(0, 8).reverse();

  return (
    <>
      <section aria-label="Platform numbers" className="grid grid-cols-2 xl:grid-cols-4 gap-2.5 sm:gap-4">
        <Kpi icon="database" tone="brand" to="/sources" label="Sources" loading={sources.isLoading}
          value={list.length ? fmt(list.length) : DASH}
          foot={list.length ? `job sources connected${DOT}${ok} synced OK` : "job sources"}
          trend={perSource.length > 1 ? { label: "New jobs per source in its last sync, largest first", values: perSource } : null} />
        <Kpi icon="layers" tone="slate" to="/jobs?posted=1" label="Jobs Discovered, 24 h" loading={events.isLoading}
          value={counts ? fmt(counts["job.discovered"]) : DASH}
          foot={counts ? `${fmt(counts["job.changed"])} changed${DOT}${counts["source.sync.completed"]} syncs` : "job events"}
          delta={discovered && discovered.length > 1 && discovered[discovered.length - 2]
            ? { pct: ((discovered[discovered.length - 1] - discovered[discovered.length - 2]) / discovered[discovered.length - 2]) * 100, title: "Last 24 hours against the 24 hours before" }
            : null}
          trend={discovered ? { values: discovered, label: "Jobs discovered per day, last 7 days" } : null} />
        <Kpi icon="users" tone="success" highlight to="/admin/users" label="Users" loading={users.isLoading}
          value={users.data ? fmt(u.length) : DASH}
          foot={users.data ? `${u.filter((x) => within(x.last_seen_at ?? x.last_login_at, WEEK)).length} active this week${DOT}${u.filter((x) => x.is_admin).length} admin` : undefined}
          trend={users.data ? {
            label: "Users seen within the last 1 to 7 days, out of all users",
            values: Array.from({ length: 7 }, (_, i) => u.filter((x) => within(x.last_seen_at ?? x.last_login_at, (i + 1) * DAY)).length),
            domain: [0, Math.max(u.length, 1) * 1.6], // a handful of users: keep the line low and gentle
            height: 30,
          } : null} />
        <Kpi icon="report" tone="violet" to="/admin/reports?tab=developer" label="Job Intelligence" loading={reports.isLoading}
          value={head?.work_model != null ? `${head.work_model}%` : run ? (run.ok ? "Done" : "Errors") : DASH}
          foot={run ? `work model accuracy${DOT}week of ${run.week}${DOT}${run.rules_version}` : "no report has run yet"}
          trend={accuracy.length > 1
            ? { values: accuracy, label: "Work model accuracy, one point per report" }
            : fields.length > 1 ? { values: fields.map((f) => f.v), label: `Latest report, accuracy by field: ${fields.map((f) => `${f.k} ${f.v}%`).join(", ")}` } : null} />
      </section>

      <PipelineStrip />

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 xl:flex-1 xl:min-h-0 md:[&>section:last-child]:col-span-2 xl:[&>section:last-child]:col-span-1">
        <AttentionCard />
        <SourcesCard sources={sources} />
        <TeamCard users={users} />
      </div>
    </>
  );
}

export default function AdminDashboard({ user }: { user: User }) {
  const [tab, setTab] = useState<"platform" | "market">("platform");
  const { sources, running, start, startError, stopping, stop, stopError } = useSync();
  const tabCls = (on: boolean) =>
    `h-9 px-4 rounded-lg border-0 text-[13px] font-semibold cursor-pointer whitespace-nowrap transition-colors ${on ? "bg-brand text-white shadow-[var(--shadow-card)]" : "bg-transparent text-body hover:text-ink"}`;

  return (
    <div className="flex flex-col gap-4 xl:h-[calc(100vh-136px)] xl:min-h-[660px]">
      <GreetingBand
        user={user}
        meta={
          <>
            {DOT}Admin
            {running ? <span className="ml-2 inline-flex items-center gap-1.5 text-brand font-semibold"><span aria-hidden="true" className="w-2 h-2 rounded-full bg-brand animate-pulse" />{stopping ? "Stopping fetch" : "Fetching jobs"}</span> : null}
          </>
        }
        actions={
          <>
            <Button variant="primary" icon="refresh" onClick={start} disabled={running} className={running ? "[&>svg]:animate-spin" : ""}>
              {running ? "Fetching…" : "Fetch Latest Jobs"}
            </Button>
            <StopFetch running={running} stopping={stopping} onStop={stop} />
          </>
        }
        below={
          <div role="tablist" aria-label="Dashboard view" className="self-start lg:self-end inline-flex p-1 rounded-xl bg-white/80 border border-line gap-1">
            <button type="button" role="tab" aria-selected={tab === "platform"} onClick={() => setTab("platform")} className={tabCls(tab === "platform")}>Platform</button>
            <button type="button" role="tab" aria-selected={tab === "market"} onClick={() => setTab("market")} className={tabCls(tab === "market")}>Market &amp; pipeline</button>
          </div>
        }
      />
      {startError ? <ErrorState error={startError} compact /> : null}
      {stopError ? <ErrorState error={stopError} compact /> : null}

      {tab === "market" ? (
        <UserDashboard user={user} embedded />
      ) : (
        <Platform sources={sources} />
      )}
    </div>
  );
}
