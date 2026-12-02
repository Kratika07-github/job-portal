<#
  Apply-Dashboard-A.ps1   (run inside D:\job portal\job-portal\frontend)

  Copper & Ink dashboard, option A "Numbers first":
   - one screen on desktop (no page scroll at 1440x900 and up)
   - 4 big numbers, India-delivery verdict as 6 number tiles, 3 short lists
   - no charts, no tables; every value from your existing API
  Replaces src\pages\UserDashboard.tsx (members, and the admin "Market & pipeline" tab).
  Backup goes to .theme-backup-dashboard-<time>\   Undo: -Restore
#>
[CmdletBinding()]
param([switch]$Restore)

$ErrorActionPreference = 'Stop'
$root = (Get-Location).Path
$utf8 = New-Object System.Text.UTF8Encoding($false)
$rel  = 'src\pages\UserDashboard.tsx'
$file = Join-Path $root $rel

if (-not (Test-Path $file) -or -not (Test-Path (Join-Path $root 'package.json'))) {
  Write-Host "Ye script frontend folder ke andar chalao:  cd 'D:\job portal\job-portal\frontend'" -ForegroundColor Red
  exit 1
}

if ($Restore) {
  $last = Get-ChildItem -Path $root -Directory -Filter '.theme-backup-dashboard-*' -Force | Sort-Object Name -Descending | Select-Object -First 1
  if (-not $last) { Write-Host "Koi dashboard backup nahi mila." -ForegroundColor Red; exit 1 }
  Copy-Item -LiteralPath (Join-Path $last.FullName $rel) -Destination $file -Force
  Write-Host "Purana dashboard wapas aa gaya ($($last.Name))." -ForegroundColor Green
  exit 0
}

$shell = [System.IO.File]::ReadAllText((Join-Path $root 'src\layout\AppShell.tsx'))
if (-not $shell.Contains('PillNav')) {
  Write-Host "Pehle Apply-CopperInk-Layout.ps1 chalao (top nav layout), phir ye script." -ForegroundColor Yellow
}

$stamp  = Get-Date -Format 'yyyyMMdd-HHmmss'
$backup = Join-Path $root ".theme-backup-dashboard-$stamp"
New-Item -ItemType Directory -Force -Path (Split-Path (Join-Path $backup $rel)) | Out-Null
Copy-Item -LiteralPath $file -Destination (Join-Path $backup $rel) -Force

$code = @'
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import {
  fetchDemandStats, fetchIntelFacets, fetchJobs, fetchOpportunities, fetchStats, fetchTargets, type User,
} from "../api";
import { ButtonLink, ErrorState, Icon, LoadingRows } from "../components/kit";
import { formatDateTime, label as labelOf, locationText, ROLE_FAMILY_LABELS, timeAgo } from "../lib/format";
import { ELIGIBILITY_ORDER, OPP_STATUS } from "../lib/labels";

/*
 * Member dashboard, Copper & Ink option A ("Numbers first").
 * One screen on desktop: greeting, 4 big numbers, the India-delivery verdict as 6 number tiles,
 * and 3 short lists. No charts, no tables. Every value comes from an existing API.
 */

const DOT = " \u00B7 ";
const DASH = "\u2014";
const OPEN = ["detected", "corroborated", "prioritized", "buyer_qualification", "nurture"];

function greeting(): string {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

const VERDICT_STYLE: Record<string, { bg: string; fg: string }> = {
  Eligible: { bg: "#E6F4EC", fg: "#1D6B42" },
  Likely: { bg: "#E3F1EF", fg: "#0F6B63" },
  Review: { bg: "#FBF1DD", fg: "#8A5A0B" },
  Unconfirmed: { bg: "#F1EEEA", fg: "#5C554D" },
  "Location limited": { bg: "#FCEEE6", fg: "#A83A12" },
  Restricted: { bg: "#FBE7E5", fg: "#A12A22" },
};

const fmt = (n: number | null | undefined) => (n == null ? DASH : n.toLocaleString("en-IN"));

/* ---------- big number tiles ---------- */

function Kpi({ label, value, foot, to, tone, loading }: {
  label: string; value: ReactNode; foot?: ReactNode; to: string; tone: "ink" | "copper" | "paper"; loading?: boolean;
}) {
  const box = tone === "ink" ? "bg-forest text-white border-forest" : tone === "copper" ? "bg-brand text-white border-brand" : "bg-white text-ink border-line hover:border-brand";
  const soft = tone === "ink" ? "text-[#CFC7BD]" : tone === "copper" ? "text-brand-soft" : "text-muted";
  return (
    <Link to={to} className={`flex flex-col gap-1.5 rounded-[20px] border px-[22px] py-[18px] no-underline transition-colors ${box}`}>
      <span className={`text-[13px] font-semibold ${soft}`}>{label}</span>
      {loading ? <span className="skeleton block h-11 w-32 rounded-lg" /> : (
        <span className="text-[44px] leading-none font-bold tracking-[-0.035em] tnum">{value}</span>
      )}
      <span className={`text-[13px] truncate ${soft}`}>{foot ?? "\u00A0"}</span>
    </Link>
  );
}

function KpiGrid() {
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
      {stats.isError ? <ErrorState error={stats.error} compact onRetry={() => stats.refetch()} /> : null}
      <section aria-label="Key numbers" className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3.5">
        <Kpi tone="ink" to="/jobs" label="Open jobs" loading={stats.isLoading}
          value={fmt(stats.data?.total_jobs)}
          foot={stats.data ? `at ${fmt(stats.data.unique_companies)} companies` : undefined} />
        <Kpi tone="paper" to="/jobs?posted=1" label="New in the last 24 hours" loading={today.isLoading}
          value={fmt(today.data?.total)} foot="posted since yesterday" />
        <Kpi tone="copper" to="/jobs?elig=Eligible%2CLikely" label="Eligible or Likely from India" loading={facets.isLoading}
          value={fmt(good)}
          foot={assessed ? `${Math.round(((good ?? 0) / assessed) * 100)}% of ${fmt(assessed)} assessed jobs` : "Agent 3 assessment"} />
        <Kpi tone="paper" to="/opportunities" label="Open opportunities" loading={demand.isLoading}
          value={fmt(open)}
          foot={byStatus ? `${byStatus.prioritized ?? 0} prioritized${DOT}${byStatus.buyer_qualification ?? 0} qualifying` : undefined} />
      </section>
    </>
  );
}

/* ---------- India delivery verdict as number tiles ---------- */

function VerdictStrip() {
  const q = useQuery({ queryKey: ["intel-facets"], queryFn: fetchIntelFacets, staleTime: 10 * 60_000, retry: false });
  const counts = new Map((q.data?.eligibility ?? []).map((e) => [e.name, e.count]));
  const total = [...counts.values()].reduce((a, b) => a + b, 0);
  return (
    <section aria-labelledby="dash-verdict" className="bg-white border border-line rounded-[20px] px-[22px] py-4 flex flex-col lg:flex-row lg:items-center gap-4 lg:gap-6">
      <div className="lg:w-[170px] shrink-0 flex flex-col gap-0.5">
        <h2 id="dash-verdict" className="m-0 text-[15px] font-bold">Deliver from India?</h2>
        <span className="text-xs text-muted">Agent 3 verdict, all assessed jobs</span>
      </div>
      {q.isLoading ? <div className="flex-1"><LoadingRows rows={2} /></div> : null}
      {q.isError ? <div className="flex-1"><ErrorState error={q.error} compact /></div> : null}
      {q.data ? (
        <div className="flex-1 grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-6 gap-2.5">
          {ELIGIBILITY_ORDER.map((name) => {
            const n = counts.get(name) ?? 0;
            const s = VERDICT_STYLE[name];
            return (
              <Link key={name} to={`/jobs?elig=${encodeURIComponent(name)}`} style={{ background: s.bg }}
                className="rounded-[14px] px-3.5 py-2.5 flex flex-col gap-0.5 no-underline text-ink hover:brightness-[0.97]">
                <span className="flex items-center gap-1.5 text-xs font-bold" style={{ color: s.fg }}>
                  <span aria-hidden="true" className="w-2 h-2 rounded-full" style={{ background: s.fg }} />{name}
                </span>
                <span className="text-[22px] font-bold tracking-[-0.02em] tnum">{fmt(n)}</span>
                <span className="text-xs text-muted">{total ? `${Math.round((n / total) * 100)}% of jobs` : DASH}</span>
              </Link>
            );
          })}
        </div>
      ) : null}
    </section>
  );
}

/* ---------- three short lists ---------- */

function ListCard({ title, link, linkText, loading, error, empty, children }: {
  title: string; link: string; linkText: string; loading: boolean; error: unknown; empty: string | null; children: ReactNode;
}) {
  return (
    <section className="bg-white border border-line rounded-[20px] px-5 pt-[18px] pb-2 flex flex-col min-h-0 overflow-hidden">
      <div className="flex items-baseline justify-between gap-2 pb-2.5">
        <h2 className="m-0 text-[15px] font-bold">{title}</h2>
        <Link to={link} className="inline-flex items-center gap-1 text-[13px] font-semibold text-brand no-underline hover:underline whitespace-nowrap">
          {linkText}<Icon name="arrowRight" size={14} />
        </Link>
      </div>
      {loading ? <LoadingRows rows={4} /> : null}
      {error ? <ErrorState error={error} compact /> : null}
      {empty ? <p className="m-0 py-3 text-sm text-muted">{empty}</p> : null}
      <ul className="m-0 p-0 list-none min-h-0 overflow-hidden">{children}</ul>
    </section>
  );
}

function Row({ to, mark, markCls, name, sub, right, rightCls }: {
  to: string; mark: ReactNode; markCls: string; name: string; sub: string; right: ReactNode; rightCls: string;
}) {
  return (
    <li className="border-t border-line-soft">
      <Link to={to} className="flex items-center gap-3 py-[9px] no-underline text-ink hover:bg-hover -mx-2 px-2 rounded-lg">
        <span aria-hidden="true" className={`w-9 h-9 shrink-0 rounded-full flex items-center justify-center font-bold text-[13px] tnum ${markCls}`}>{mark}</span>
        <span className="flex-1 min-w-0 flex flex-col">
          <span className="text-sm font-semibold truncate">{name}</span>
          <span className="text-xs text-muted truncate">{sub}</span>
        </span>
        <span className={`shrink-0 text-xs font-bold px-2.5 py-[3px] rounded-full whitespace-nowrap tnum ${rightCls}`}>{right}</span>
      </Link>
    </li>
  );
}

function BestFitJobs() {
  const q = useQuery({
    queryKey: ["jobs", "dash-bestfit"],
    queryFn: () => fetchJobs({ eligibility: "Eligible,Likely", postedDays: 2, unique: true, page: 1, pageSize: 6 }),
  });
  const items = q.data?.items ?? [];
  return (
    <ListCard title="Best-fit jobs, last 2 days" link="/jobs?elig=Eligible%2CLikely&posted=2&unique=1"
      linkText={q.data ? `See all ${fmt(q.data.total)}` : "See all"}
      loading={q.isLoading} error={q.isError ? q.error : null}
      empty={q.data && !items.length ? "No Eligible or Likely jobs in the last 2 days." : null}>
      {items.slice(0, 5).map((j) => (
        <Row key={j.id} to={`/jobs/${j.id}`}
          mark={(j.company ?? "?").trim().charAt(0).toUpperCase() || "?"} markCls="bg-forest text-white"
          name={j.title ?? "(no title)"}
          sub={`${j.company ?? "Company not given"}${DOT}${locationText(j.location_raw, j.countries_allowed)}${DOT}${timeAgo(j.posted_at)}`}
          right={j.eligibility ?? DASH}
          rightCls={j.eligibility === "Eligible" ? "bg-success-soft text-success" : "bg-teal-soft text-teal"} />
      ))}
    </ListCard>
  );
}

function TopOpportunities() {
  const q = useQuery({ queryKey: ["opportunities", "dash-top"], queryFn: () => fetchOpportunities({ page: 1, pageSize: 5 }) });
  const items = q.data?.items ?? [];
  return (
    <ListCard title="Top opportunities" link="/opportunities" linkText="Pipeline"
      loading={q.isLoading} error={q.isError ? q.error : null}
      empty={q.data && !items.length ? "No open opportunities yet." : null}>
      {items.map((o) => (
        <Row key={o.id} to={`/opportunities?open=${o.id}`}
          mark={o.score != null ? o.score.toFixed(1) : DASH} markCls="bg-forest text-white text-xs"
          name={o.company ?? o.company_key}
          sub={`${labelOf(ROLE_FAMILY_LABELS, o.role_family)}${o.recent_openings != null ? `${DOT}${o.recent_openings} new in 14 days` : ""}`}
          right={OPP_STATUS[o.status]?.label ?? o.status} rightCls="bg-brand-soft text-brand-dark" />
      ))}
    </ListCard>
  );
}

function HiringCompanies() {
  const q = useQuery({ queryKey: ["targets", { hiring: true }], queryFn: () => fetchTargets({ hiring: true }) });
  const top = [...(q.data ?? [])].sort((a, b) => b.jobs_7d - a.jobs_7d).slice(0, 5);
  return (
    <ListCard title="Hiring most this week" link="/targets?hiring=1" linkText="All companies"
      loading={q.isLoading} error={q.isError ? q.error : null}
      empty={q.data && !top.length ? "No target company posted this week." : null}>
      {top.map((t) => (
        <Row key={t.id} to={`/companies/${t.id}`}
          mark={(t.name ?? "?").trim().charAt(0).toUpperCase() || "?"} markCls="bg-brand-soft text-brand-dark"
          name={t.name} sub={t.top_titles?.split(";")[0] ?? DASH}
          right={fmt(t.jobs_7d)} rightCls="text-ink !text-sm !px-0" />
      ))}
    </ListCard>
  );
}

/* ---------- page ---------- */

function Greeting({ user }: { user: User }) {
  const first = (user.name || user.email.split("@")[0]).split(/\s+/)[0];
  const stats = useQuery({ queryKey: ["stats"], queryFn: fetchStats });
  const date = new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  return (
    <div className="flex flex-wrap items-end justify-between gap-4">
      <div className="flex flex-col gap-1">
        <span className="text-[13px] font-semibold text-subtle">
          {date}{stats.data?.last_sync_at ? `${DOT}synced ${formatDateTime(stats.data.last_sync_at)}` : ""}
        </span>
        <h1 className="m-0 text-[30px] sm:text-[34px] leading-[1.05] font-bold tracking-[-0.03em] text-ink">{greeting()}, {first}</h1>
      </div>
      <div className="flex flex-wrap gap-2">
        <ButtonLink to="/jobs?elig=Eligible%2CLikely" variant="dark" icon="search">Find deliverable jobs</ButtonLink>
        <ButtonLink to="/opportunities" variant="secondary" icon="trend">Open pipeline</ButtonLink>
      </div>
    </div>
  );
}

/** Member dashboard (also the admin "Market & pipeline" tab when embedded). Fits one screen on desktop. */
export default function UserDashboard({ user, embedded = false }: { user: User; embedded?: boolean }) {
  return (
    <div className={`flex flex-col gap-[18px] ${embedded ? "" : "xl:h-[calc(100vh-168px)] xl:min-h-[640px]"}`}>
      {embedded ? null : <Greeting user={user} />}
      <KpiGrid />
      <VerdictStrip />
      <div className="grid grid-cols-1 lg:grid-cols-2 xl:grid-cols-3 gap-3.5 xl:flex-1 xl:min-h-0">
        <BestFitJobs />
        <TopOpportunities />
        <HiringCompanies />
      </div>
    </div>
  );
}
'@
[System.IO.File]::WriteAllText($file, ($code -replace "`r?`n", "`n"), $utf8)

$gi = Join-Path $root '.gitignore'
$line = '.theme-backup-*/'
if (-not (Test-Path $gi) -or -not ((Get-Content $gi) -contains $line)) { Add-Content -Path $gi -Value $line }

Write-Host ""
Write-Host "Option A dashboard lag gaya: $rel" -ForegroundColor Green
Write-Host "Browser me http://localhost:5173 par Ctrl+Shift+R dabao."
Write-Host "Backup: $backup" -ForegroundColor DarkGray
Write-Host "Undo  : powershell -ExecutionPolicy Bypass -File .\Apply-Dashboard-A.ps1 -Restore" -ForegroundColor DarkGray
