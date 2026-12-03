import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import {
  fetchAdminUsers, fetchDemandStats, fetchEvents, fetchIntelReports, fetchNotifications, fetchSourceHealth, type User,
} from "../api";
import { Button, ErrorState, LoadingRows } from "../components/kit";
import StopFetch from "../components/StopFetch";
import { useSync } from "../hooks/useSync";
import { formatDateTime, timeAgo } from "../lib/format";
import { OPP_STATUS } from "../lib/labels";
import { displayName } from "../lib/name";
import UserDashboard, { fmt, greeting, Kpi, ListCard, Row } from "./UserDashboard";

/*
 * Admin dashboard, Copper & Ink "numbers first": one screen on desktop.
 * 4 big platform numbers, the opportunity pipeline as number tiles, and 3 scrolling cards
 * (what needs attention, source sync, team). "Market & pipeline" shows the member dashboard.
 */

const DOT = " \u00B7 ";
const DASH = "\u2014";
const WEEK = 7 * 24 * 3_600_000;
const within = (iso: string | null | undefined, ms: number) => Boolean(iso && Date.now() - new Date(iso).getTime() < ms);

const PIPE = ["detected", "corroborated", "prioritized", "buyer_qualification", "nurture", "confirmed", "rejected"];
const PIPE_STYLE: Record<string, { bg: string; fg: string }> = {
  detected: { bg: "#F1EEEA", fg: "#5C554D" },
  corroborated: { bg: "#E5F0F8", fg: "#1E5F8C" },
  prioritized: { bg: "#FCEEE6", fg: "#A83A12" },
  buyer_qualification: { bg: "#FBF1DD", fg: "#8A5A0B" },
  nurture: { bg: "#E3F1EF", fg: "#0F6B63" },
  confirmed: { bg: "#E6F4EC", fg: "#1D6B42" },
  rejected: { bg: "#FBE7E5", fg: "#A12A22" },
};
const LEVEL_STYLE: Record<string, string> = {
  critical: "bg-danger-soft text-danger",
  warning: "bg-warning-soft text-warning",
  info: "bg-info-soft text-info",
};
const SOURCE_STYLE: Record<string, string> = {
  ok: "bg-success-soft text-success",
  running: "bg-info-soft text-info",
  failed: "bg-danger-soft text-danger",
  never_run: "bg-canvas text-muted",
};
const SOURCE_LABEL: Record<string, string> = { ok: "OK", running: "Running", failed: "Failed", never_run: "Never run" };

function PipelineStrip() {
  const q = useQuery({ queryKey: ["demand-stats"], queryFn: fetchDemandStats });
  const by = q.data?.triggers_by_status ?? {};
  return (
    <section aria-labelledby="adm-pipe" className="bg-white border border-line rounded-[20px] px-4 sm:px-[22px] py-4 flex flex-col lg:flex-row lg:items-center gap-4 lg:gap-6">
      <div className="lg:w-[170px] shrink-0 flex flex-col gap-0.5">
        <h2 id="adm-pipe" className="m-0 text-[15px] font-bold">Opportunity pipeline</h2>
        <span className="text-xs text-muted">{q.data ? `${fmt(q.data.companies)} companies${DOT}${q.data.snapshot_days} days of history` : "Agent 4"}</span>
      </div>
      {q.isLoading ? <div className="flex-1"><LoadingRows rows={2} /></div> : null}
      {q.isError ? <div className="flex-1"><ErrorState error={q.error} compact /></div> : null}
      {q.data ? (
        <div className="flex-1 grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-7 gap-2.5">
          {PIPE.map((k) => {
            const s = PIPE_STYLE[k];
            return (
              <Link key={k} to={`/opportunities?status=${k}`} style={{ background: s.bg }}
                className="rounded-[14px] px-3.5 py-2.5 flex flex-col gap-0.5 no-underline text-ink hover:brightness-[0.97] min-w-0">
                <span className="flex items-center gap-1.5 text-xs font-bold truncate" style={{ color: s.fg }}>
                  <span aria-hidden="true" className="w-2 h-2 rounded-full shrink-0" style={{ background: s.fg }} />{OPP_STATUS[k]?.label ?? k}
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
    <ListCard title="Needs attention" link="/sources" linkText={health.data ? `${health.data.counts.critical} critical${DOT}${health.data.counts.warning} warn` : "Sources"}
      loading={health.isLoading || notes.isLoading} error={health.isError ? health.error : null} empty={empty}
      items={items}
      row={(a) => (
        <Row key={a.key} to={a.to}
          mark={a.level === "critical" ? "!" : a.level === "warning" ? "?" : "i"}
          markCls={a.level === "critical" ? "bg-danger text-white" : a.level === "warning" ? "bg-warning-soft text-warning" : "bg-info-soft text-info"}
          name={a.title} sub={`${a.sub}${a.at ? `${DOT}${timeAgo(a.at)}` : ""}`}
          right={a.level} rightCls={LEVEL_STYLE[a.level] ?? "bg-canvas text-body"} />
      )} />
  );
}

function SourcesCard({ sources }: { sources: ReturnType<typeof useSync>["sources"] }) {
  const order = (s: string) => (s === "failed" ? 0 : s === "running" ? 1 : s === "never_run" ? 3 : 2);
  const list = [...(sources.data?.sources ?? [])].sort((a, b) => order(a.status) - order(b.status));
  return (
    <ListCard title="Source sync" link="/sources" linkText={sources.data ? `All ${list.length}` : "Manage"}
      loading={sources.isLoading} error={sources.isError ? sources.error : null}
      empty={sources.data && !list.length ? "No sources set up yet." : null}
      items={list}
      row={(s) => (
        <Row key={s.name} to="/sources"
          mark={s.last_new_jobs != null ? (s.last_new_jobs > 999 ? "1k+" : String(s.last_new_jobs)) : DASH}
          markCls={s.status === "failed" ? "bg-danger text-white text-[11px]" : "bg-forest text-white text-[11px]"}
          name={s.display_name}
          sub={`${s.last_sync_at ? `synced ${formatDateTime(s.last_sync_at)}` : "never synced"}${s.last_new_jobs != null ? `${DOT}${s.last_new_jobs} new` : ""}${s.status === "failed" && s.last_error ? `${DOT}${s.last_error}` : ""}`}
          right={SOURCE_LABEL[s.status] ?? s.status} rightCls={SOURCE_STYLE[s.status] ?? "bg-canvas text-body"} />
      )} />
  );
}

function TeamCard({ users }: { users: { data?: Awaited<ReturnType<typeof fetchAdminUsers>>; isLoading: boolean; isError: boolean; error: unknown } }) {
  const seen = (u: { last_seen_at: string | null; last_login_at: string | null }) => u.last_seen_at ?? u.last_login_at ?? "";
  const list = [...(users.data ?? [])].sort((a, b) => seen(b).localeCompare(seen(a)));
  return (
    <ListCard title="Team" link="/admin/users" linkText="All users"
      loading={users.isLoading} error={users.isError ? users.error : null}
      empty={users.data && !list.length ? "No users yet." : null}
      items={list}
      row={(u) => {
        const s = seen(u);
        const active = within(s, WEEK);
        return (
          <Row key={u.id} to="/admin/users"
            mark={(u.name || u.email).split(/[\s@._-]+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase()}
            markCls={u.is_admin ? "bg-forest text-white" : "bg-brand-soft text-brand-dark"}
            name={displayName(u)}
            sub={`${u.is_admin ? "Admin" : "Member"}${DOT}${s ? `seen ${timeAgo(s).toLowerCase()}` : "never signed in"}`}
            right={active ? "Active" : "Idle"} rightCls={active ? "bg-success-soft text-success" : "bg-canvas text-muted"} />
        );
      }} />
  );
}

function Platform({ sources }: { sources: ReturnType<typeof useSync>["sources"] }) {
  const users = useQuery({ queryKey: ["admin-users"], queryFn: fetchAdminUsers });
  const events = useQuery({ queryKey: ["events", 24], queryFn: () => fetchEvents(24, 1) });
  const reports = useQuery({ queryKey: ["intel-reports"], queryFn: fetchIntelReports, retry: false });
  const list = sources.data?.sources ?? [];
  const ok = list.filter((s) => s.status === "ok").length;
  const counts = events.data?.counts;
  const u = users.data ?? [];
  const run = reports.data?.items[0];
  const head = run?.headline;

  return (
    <>
      <section aria-label="Platform numbers" className="grid grid-cols-2 xl:grid-cols-4 gap-2.5 sm:gap-3.5">
        <Kpi tone="ink" to="/sources" label="Sources" loading={sources.isLoading}
          value={list.length ? fmt(list.length) : DASH}
          foot={list.length ? `job sources connected${DOT}${ok} synced OK` : "job sources"} />
        <Kpi tone="paper" to="/jobs?posted=1" label="Jobs discovered, 24 h" loading={events.isLoading}
          value={counts ? fmt(counts["job.discovered"]) : DASH}
          foot={counts ? `${fmt(counts["job.changed"])} changed${DOT}${counts["source.sync.completed"]} syncs` : "job events"} />
        <Kpi tone="copper" to="/admin/users" label="Users" loading={users.isLoading}
          value={users.data ? fmt(u.length) : DASH}
          foot={users.data ? `${u.filter((x) => within(x.last_seen_at ?? x.last_login_at, WEEK)).length} active this week${DOT}${u.filter((x) => x.is_admin).length} admin` : undefined} />
        <Kpi tone="paper" to="/admin/intel-reports" label="Intel report" loading={reports.isLoading}
          value={head?.work_model != null ? `${head.work_model}%` : run ? (run.ok ? "Done" : "Errors") : DASH}
          foot={run ? `work model accuracy${DOT}week of ${run.week}${DOT}${run.rules_version}` : "no report has run yet"} />
      </section>

      <PipelineStrip />

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3.5 xl:flex-1 xl:min-h-0 md:[&>section:last-child]:col-span-2 xl:[&>section:last-child]:col-span-1">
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
  const first = displayName(user).split(/\s+/)[0];
  const date = new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  const tabCls = (on: boolean) =>
    `h-9 px-4 rounded-full border-0 text-[13px] font-semibold cursor-pointer whitespace-nowrap ${on ? "bg-forest text-white" : "bg-transparent text-muted hover:text-ink"}`;

  return (
    <div className="flex flex-col gap-[18px] xl:h-[calc(100vh-168px)] xl:min-h-[640px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-1 min-w-0">
          <span className="text-[13px] font-semibold text-subtle">
            {date}{DOT}Admin
            {running ? <span className="ml-2 inline-flex items-center gap-1.5 text-brand"><span aria-hidden="true" className="w-2 h-2 rounded-full bg-brand animate-pulse" />{stopping ? "Stopping fetch" : "Fetching jobs"}</span> : null}
          </span>
          <h1 className="m-0 text-[30px] sm:text-[34px] leading-[1.05] font-bold tracking-[-0.03em] text-ink">{greeting()}, {first}</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div role="tablist" aria-label="Dashboard view" className="inline-flex p-1 rounded-full bg-white border border-line gap-1">
            <button type="button" role="tab" aria-selected={tab === "platform"} onClick={() => setTab("platform")} className={tabCls(tab === "platform")}>Platform</button>
            <button type="button" role="tab" aria-selected={tab === "market"} onClick={() => setTab("market")} className={tabCls(tab === "market")}>Market &amp; pipeline</button>
          </div>
          <Button variant="primary" icon="refresh" onClick={start} disabled={running} className={running ? "[&>svg]:animate-spin" : ""}>
            {running ? "Fetching\u2026" : "Fetch latest jobs"}
          </Button>
          <StopFetch running={running} stopping={stopping} onStop={stop} />
        </div>
      </div>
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