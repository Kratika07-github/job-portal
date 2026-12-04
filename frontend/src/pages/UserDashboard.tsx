import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQueries, useQuery } from "@tanstack/react-query";

import {
  fetchDemandStats, fetchIntelFacets, fetchJobs, fetchOpportunities, fetchStats, fetchTargets, type User,
} from "../api";
import SaveJobButton from "../components/SaveJobButton";
import SmartSearch from "../components/SmartSearch";
import { CompanyLogo, DeltaChip, ErrorState, Icon, LoadingRows, Sparkline, tileTone, type IconName } from "../components/kit";
import { formatDateTime, label as labelOf, locationText, ROLE_FAMILY_LABELS, timeAgo } from "../lib/format";
import { ELIGIBILITY_ORDER, OPP_STATUS, VERDICT, verdictOf } from "../lib/labels";
import { hostOf, useCompanyDomains } from "../lib/logos";
import { displayName } from "../lib/name";

/*
 * Member dashboard, teal theme (reference: "Ziventra Global Demand Dashboard").
 * One screen on desktop: greeting band with search, 4 numbers, the India-delivery verdict as 6 tiles,
 * and 3 short lists. Every value comes from an existing API: no trends or sparklines until there is history for them.
 */

const DOT = " · ";
const DASH = "—";
const OPEN = ["detected", "corroborated", "prioritized", "buyer_qualification", "nurture"];

export function greeting(): string {
  const h = new Date().getHours();
  return h < 12 ? "Good Morning" : h < 17 ? "Good Afternoon" : "Good Evening";
}

export const fmt = (n: number | null | undefined) => (n == null ? DASH : n.toLocaleString("en-IN"));

/** Initials tile for a company (no logos in our data), shared with the kit's LetterTile. */
export const initialTile = tileTone;

/** Dashboard status pill for an opportunity status. */
export const OPP_PILL: Record<string, string> = {
  detected: "bg-unconfirmed-soft text-unconfirmed",
  corroborated: "bg-info-soft text-info",
  prioritized: "bg-orange-soft text-orange",
  buyer_qualification: "bg-review-soft text-review",
  nurture: "bg-likely-soft text-likely",
  confirmed: "bg-eligible-soft text-eligible",
  rejected: "bg-restricted-soft text-restricted",
};

/* ---------- greeting band (shared with the admin dashboard) ---------- */

function Ridges() {
  // soft mountain ridges, drawn with three polygons in the brand colour at low opacity
  return (
    <svg aria-hidden="true" viewBox="0 0 600 160" preserveAspectRatio="xMaxYMax slice" className="absolute right-0 bottom-0 h-full w-[60%] text-brand hidden md:block">
      <path d="M0 160 L120 96 L190 120 L300 52 L380 92 L460 40 L540 86 L600 64 L600 160 Z" fill="currentColor" opacity="0.05" />
      <path d="M60 160 L170 112 L250 134 L350 84 L430 118 L520 76 L600 104 L600 160 Z" fill="currentColor" opacity="0.06" />
      <path d="M180 160 L280 128 L360 146 L450 112 L540 138 L600 124 L600 160 Z" fill="currentColor" opacity="0.05" />
    </svg>
  );
}

export function GreetingBand({ user, meta, actions, below }: {
  user: User; meta?: ReactNode; actions?: ReactNode; below?: ReactNode;
}) {
  const first = displayName(user).split(/\s+/)[0];
  const date = new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "short", year: "numeric" });
  return (
    <section aria-label="Welcome" className="zv-hero relative rounded-[22px] px-5 sm:px-7 py-5 sm:py-6">
      <div aria-hidden="true" className="absolute inset-0 overflow-hidden rounded-[22px] pointer-events-none"><Ridges /></div>
      <div className="relative flex flex-col lg:flex-row lg:items-center justify-between gap-4 lg:gap-6">
        <div className="flex flex-col gap-1 min-w-0">
          <span className="text-[13px] font-medium text-body">{date}{meta}</span>
          <h1 className="m-0 text-[28px] sm:text-[32px] leading-[1.1] font-bold tracking-[-0.025em] text-ink">{greeting()}, {first}</h1>
          <p className="m-0 text-[15px] text-body">Here{"’"}s what{"’"}s happening in the global job market today.</p>
        </div>
        <div className="flex flex-col items-stretch lg:items-end gap-2.5 w-full lg:w-auto">
          <div className="flex flex-col sm:flex-row sm:items-center gap-2.5 sm:gap-3">
            <div className="w-full sm:flex-1 lg:w-[400px] xl:w-[460px] lg:flex-none"><SmartSearch user={user} variant="light" /></div>
            {actions ? (
              <div className="flex items-center gap-2.5 sm:pl-3 sm:border-l sm:border-line-strong/70">{actions}</div>
            ) : null}
          </div>
          {below}
        </div>
      </div>
    </section>
  );
}

/* ---------- number cards ---------- */

export type KpiTone = "brand" | "slate" | "success" | "violet" | "info";
const KPI_LINE: Record<KpiTone, string> = {
  brand: "text-eligible", slate: "text-info", success: "text-eligible", violet: "text-violet", info: "text-info",
};
// icon tiles as in the reference: soft tint, mid-tone icon, thin stroke
const KPI_ICON: Record<KpiTone, string> = {
  brand: "bg-brand-soft text-brand",
  slate: "bg-line-soft text-body",
  success: "bg-eligible-soft text-eligible",
  violet: "bg-line-soft text-body",
  info: "bg-info-soft text-info",
};

export function Kpi({ label, value, foot, to, icon, tone = "brand", highlight = false, loading, trend, delta }: {
  label: string; value: ReactNode; foot?: ReactNode; to: string; icon: IconName; tone?: KpiTone; highlight?: boolean; loading?: boolean;
  trend?: { values: number[]; label: string; domain?: [number, number]; height?: number } | null; delta?: { pct: number | null; title: string } | null;
}) {
  const graph = Boolean(trend && trend.values.length > 1);
  return (
    <Link to={to} className={`relative flex items-start gap-3.5 rounded-2xl border px-4 py-4 sm:px-5 sm:py-[18px] no-underline text-ink min-w-0 shadow-[var(--shadow-card)] transition-[box-shadow,transform,border-color] hover:shadow-[var(--shadow-card-hover)] hover:-translate-y-px ${
      highlight ? "bg-mint border-eligible/20 hover:border-eligible/40" : "bg-white border-line hover:border-brand/30"
    }`}>
      <span aria-hidden="true" className={`hidden sm:flex w-14 h-14 shrink-0 rounded-2xl items-center justify-center ${KPI_ICON[tone]}`}>
        <Icon name={icon} size={28} strokeWidth={1.75} />
      </span>
      <span className="flex flex-col gap-1 min-w-0">
        <span className="text-[13px] font-medium text-body truncate">{label}</span>
        {loading ? <span className="skeleton block h-9 w-28 rounded-lg" /> : (
          <span className="text-[26px] sm:text-[30px] xl:text-[32px] leading-none font-bold tracking-[-0.03em] tnum truncate">{value}</span>
        )}
        <span className={`text-[13px] text-muted truncate ${graph ? "sm:pr-28" : ""}`}>{foot ?? "\u00A0"}</span>
      </span>
      {delta ? <span className="absolute top-3 right-3 sm:top-4 sm:right-4"><DeltaChip pct={delta.pct} title={delta.title} /></span> : null}
      {trend ? <Sparkline values={trend.values} label={trend.label} domain={trend.domain} height={trend.height} className={`hidden sm:block absolute right-4 bottom-3 ${KPI_LINE[tone]}`} /> : null}
    </Link>
  );
}

/** Jobs posted per day for the last 8 days (oldest first), from real counts: posted within 1..8 days. */
function useDailyPosted(eligibility?: string) {
  const qs = useQueries({
    queries: Array.from({ length: 8 }, (_, i) => ({
      queryKey: ["jobs", "daily-posted", eligibility ?? "all", i + 1],
      queryFn: () => fetchJobs({ postedDays: i + 1, eligibility, page: 1, pageSize: 1 }),
      staleTime: 10 * 60_000,
    })),
  });
  if (qs.some((q) => !q.data)) return null;
  const within = qs.map((q) => q.data!.total);
  const daily = within.map((v, i) => (i === 0 ? v : Math.max(0, v - within[i - 1]))); // [last 24 h, day before, ...]
  return daily.reverse();
}
const dayChange = (d: number[] | null) => {
  if (!d || d.length < 2) return null;
  const now = d[d.length - 1], prev = d[d.length - 2];
  return prev ? ((now - prev) / prev) * 100 : null;
};

function KpiGrid() {
  const all = useDailyPosted();
  const goodDaily = useDailyPosted("Eligible,Likely");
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
      <section aria-label="Key numbers" className="grid grid-cols-2 xl:grid-cols-4 gap-2.5 sm:gap-4">
        <Kpi to="/jobs" icon="briefcaseClassic" tone="brand" label="Open Jobs" loading={stats.isLoading}
          value={fmt(stats.data?.total_jobs)}
          foot={stats.data ? `at ${fmt(stats.data.unique_companies)} companies` : undefined}
          trend={all ? { values: all, label: "Jobs posted per day, last 8 days" } : null} />
        <Kpi to="/jobs?posted=1" icon="layers" tone="slate" label="New in Last 24 Hours" loading={today.isLoading}
          value={fmt(today.data?.total)} foot="posted since yesterday"
          delta={all ? { pct: dayChange(all), title: "Last 24 hours against the 24 hours before" } : null}
          trend={all ? { values: all, label: "New jobs per day, last 8 days" } : null} />
        <Kpi to="/jobs?elig=Eligible%2CLikely" icon="target" tone="success" highlight label="Eligible or Likely from India" loading={facets.isLoading}
          value={fmt(good)}
          foot={assessed ? `${Math.round(((good ?? 0) / assessed) * 100)}% of ${fmt(assessed)} assessed jobs` : "Agent 3 assessment"}
          delta={goodDaily ? { pct: dayChange(goodDaily), title: "Eligible or Likely jobs posted in the last 24 hours against the 24 hours before" } : null}
          trend={goodDaily ? { values: goodDaily, label: "Eligible or Likely jobs posted per day, last 8 days" } : null} />
        <Kpi to="/opportunities" icon="zap" tone="violet" label="Open Opportunities" loading={demand.isLoading}
          value={fmt(open)}
          foot={byStatus ? `${byStatus.prioritized ?? 0} prioritized${DOT}${byStatus.buyer_qualification ?? 0} qualifying` : undefined}
          trend={byStatus ? { label: `Open opportunities by stage, Detected to Nurture: ${OPEN.map((k) => `${OPP_STATUS[k]?.label ?? k} ${byStatus[k] ?? 0}`).join(", ")}`, values: OPEN.map((k) => byStatus[k] ?? 0) } : null} />
      </section>
    </>
  );
}

/* ---------- India delivery verdict as 6 tiles in one white card ---------- */

function VerdictStrip() {
  const q = useQuery({ queryKey: ["intel-facets"], queryFn: fetchIntelFacets, staleTime: 10 * 60_000, retry: false });
  const counts = new Map((q.data?.eligibility ?? []).map((e) => [e.name, e.count]));
  const total = [...counts.values()].reduce((a, b) => a + b, 0);
  return (
    <section aria-labelledby="dash-verdict" className="bg-white border border-line rounded-2xl shadow-[var(--shadow-card)] px-4 sm:px-5 py-4 flex flex-col lg:flex-row lg:items-center gap-4 lg:gap-5">
      <div className="lg:w-[250px] shrink-0 flex items-center gap-3 lg:pr-5 lg:border-r lg:border-line">
        <span aria-hidden="true" className="w-11 h-11 shrink-0 rounded-xl bg-brand-soft text-brand flex items-center justify-center"><Icon name="globe" size={22} /></span>
        <span className="flex flex-col gap-0.5 min-w-0">
          <h2 id="dash-verdict" className="m-0 text-[16px] font-semibold text-ink">India Delivery Verdict</h2>
          <span className="text-[13px] text-muted">Agent 3 verdict, all assessed jobs</span>
        </span>
      </div>
      {q.isLoading ? <div className="flex-1"><LoadingRows rows={2} /></div> : null}
      {q.isError ? <div className="flex-1"><ErrorState error={q.error} compact /></div> : null}
      {q.data ? (
        <div className="flex-1 grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-6 gap-2.5">
          {ELIGIBILITY_ORDER.map((name) => {
            const n = counts.get(name) ?? 0;
            const v = VERDICT[name];
            return (
              <Link key={name} to={`/jobs?elig=${encodeURIComponent(name)}`}
                className={`rounded-xl px-3.5 py-2.5 flex flex-col gap-0.5 no-underline text-ink min-w-0 transition-shadow hover:shadow-[var(--shadow-card-hover)] ${v.tile}`}>
                <span className={`flex items-center gap-1.5 text-[13px] font-semibold truncate ${v.text}`}>
                  <Icon name={v.icon} size={16} strokeWidth={2.2} />{name}
                </span>
                <span className="text-[22px] font-bold tracking-[-0.02em] tnum">{fmt(n)}</span>
                <span className="text-xs text-body">{total ? `${Math.round((n / total) * 100)}% of jobs` : DASH}</span>
              </Link>
            );
          })}
        </div>
      ) : null}
    </section>
  );
}

/* ---------- three list cards: same card size, the list scrolls top to bottom inside ---------- */

export function ListCard<T>({ title, icon, link, linkText, loading, error, empty, items, row }: {
  title: string; icon: IconName; link: string; linkText: string; loading: boolean; error: unknown; empty: string | null;
  items: T[]; row: (item: T) => ReactNode;
}) {
  return (
    <section aria-label={title} className="bg-white border border-line rounded-2xl shadow-[var(--shadow-card)] pl-4 sm:pl-5 pr-2 pt-4 pb-3 flex flex-col min-h-0 h-[392px] xl:h-auto overflow-hidden">
      <div className="flex items-center justify-between gap-2 pb-3 pr-2 sm:pr-3 border-b border-line-soft">
        <h2 className="m-0 flex items-center gap-2.5 text-[16px] font-semibold text-ink truncate">
          <Icon name={icon} size={19} className="text-brand" />{title}
        </h2>
        <Link to={link} className="inline-flex items-center gap-1 text-[13px] font-semibold text-brand no-underline hover:underline whitespace-nowrap">
          {linkText}<Icon name="arrowRight" size={14} />
        </Link>
      </div>
      {loading ? <div className="pr-3 pt-2"><LoadingRows rows={4} /></div> : null}
      {error ? <div className="pt-2"><ErrorState error={error} compact /></div> : null}
      {empty ? <p className="m-0 py-3 text-sm text-muted">{empty}</p> : null}
      <ul tabIndex={0} aria-label={`${title}, scroll for more`} className="cu-scroll m-0 p-0 pr-2 list-none flex-1 min-h-0 overflow-y-auto overscroll-contain focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/30 rounded-lg">
        {items.map(row)}
      </ul>
      {items.length ? <p className="m-0 pt-2 pr-3 text-[11px] text-muted text-right">Showing {items.length}</p> : null}
    </section>
  );
}

export function Row({ to, mark, markCls, name, sub, right, rightCls, action }: {
  to: string; mark: ReactNode; markCls: string; name: string; sub: string; right: ReactNode; rightCls: string; action?: ReactNode;
}) {
  return (
    <li className="border-t border-line-soft first:border-t-0 flex items-center gap-2">
      <Link to={to} className="flex-1 min-w-0 flex items-center gap-3 py-2.5 no-underline text-ink hover:bg-hover -mx-2 px-2 rounded-xl">
        <span aria-hidden="true" className={`w-10 h-10 shrink-0 rounded-xl flex items-center justify-center font-bold text-[14px] tnum ${markCls}`}>{mark}</span>
        <span className="flex-1 min-w-0 flex flex-col gap-0.5">
          <span className="text-[14px] font-semibold truncate">{name}</span>
          <span className="text-xs text-muted truncate">{sub}</span>
        </span>
        <span className={`shrink-0 text-xs font-semibold px-2.5 py-1 rounded-full whitespace-nowrap tnum ${rightCls}`}>{right}</span>
      </Link>
      {action}
    </li>
  );
}

function BestFitJobs() {
  const logos = useCompanyDomains();
  const q = useQuery({
    queryKey: ["jobs", "dash-bestfit-20"],
    queryFn: () => fetchJobs({ eligibility: "Eligible,Likely", postedDays: 2, unique: true, page: 1, pageSize: 20 }),
  });
  const items = q.data?.items ?? [];
  return (
    <ListCard title="Best-fit Jobs, Last 2 Days" icon="target" link="/jobs?elig=Eligible%2CLikely&posted=2"
      linkText={q.data ? `See all ${fmt(q.data.total)}` : "See all"}
      loading={q.isLoading} error={q.isError ? q.error : null}
      empty={q.data && !items.length ? "No Eligible or Likely jobs in the last 2 days." : null}
      items={items}
      row={(j) => {
        const place = locationText(j.location_raw, j.countries_allowed);
        return (
          <Row key={j.id} to={`/jobs/${j.id}`}
            mark={<CompanyLogo name={j.company} domain={logos.byName(j.company)} />} markCls=""
            name={j.title ?? "(no title)"}
            sub={`${j.company ?? "Company not given"}${DOT}${place}${DOT}${timeAgo(j.posted_at)}`}
            right={j.eligibility ?? DASH}
            rightCls={verdictOf(j.eligibility)?.pill ?? "bg-unconfirmed-soft text-unconfirmed"}
            action={<SaveJobButton size="sm" job={{ id: j.id, title: j.title, company: j.company, location: place, eligibility: j.eligibility ?? null }} />} />
        );
      }} />
  );
}

function TopOpportunities() {
  const logos = useCompanyDomains();
  const q = useQuery({ queryKey: ["opportunities", "dash-top-20"], queryFn: () => fetchOpportunities({ page: 1, pageSize: 20 }) });
  const items = q.data?.items ?? [];
  return (
    <ListCard title="Top Opportunities" icon="chart" link="/opportunities" linkText={q.data ? `Pipeline ${fmt(q.data.total)}` : "Pipeline"}
      loading={q.isLoading} error={q.isError ? q.error : null}
      empty={q.data && !items.length ? "No open opportunities yet." : null}
      items={items}
      row={(o) => (
        <Row key={o.id} to={`/opportunities?open=${o.id}`}
          mark={<CompanyLogo name={o.company ?? o.company_key} domain={logos.byId(o.target_id) ?? logos.byName(o.company)} />} markCls=""
          name={o.company ?? o.company_key}
          sub={`${o.score != null ? `Score ${o.score.toFixed(1)}${DOT}` : ""}${labelOf(ROLE_FAMILY_LABELS, o.role_family)}${o.recent_openings != null ? `${DOT}${o.recent_openings} new in 14 days` : ""}`}
          right={OPP_STATUS[o.status]?.label ?? o.status} rightCls={OPP_PILL[o.status] ?? "bg-unconfirmed-soft text-unconfirmed"} />
      )} />
  );
}

function HiringCompanies() {
  const q = useQuery({ queryKey: ["targets", { hiring: true }], queryFn: () => fetchTargets({ hiring: true }) });
  const top = [...(q.data ?? [])].sort((a, b) => b.jobs_7d - a.jobs_7d).slice(0, 20);
  return (
    <ListCard title="Hiring Most This Week" icon="building" link="/targets?hiring=1" linkText="All Companies"
      loading={q.isLoading} error={q.isError ? q.error : null}
      empty={q.data && !top.length ? "No target company posted this week." : null}
      items={top}
      row={(t) => {
        return (
          <Row key={t.id} to={`/companies/${t.id}`}
            mark={<CompanyLogo name={t.name} domain={hostOf(t.website)} />} markCls=""
            name={t.name} sub={t.top_titles?.split(";")[0] ?? DASH}
            right={fmt(t.jobs_7d)} rightCls="text-ink !text-[15px] !font-bold !px-0" />
        );
      }} />
  );
}

/* ---------- page ---------- */

/** Member dashboard (also the admin "Market & pipeline" tab when embedded). Fits one screen on desktop. */
export default function UserDashboard({ user, embedded = false }: { user: User; embedded?: boolean }) {
  const stats = useQuery({ queryKey: ["stats"], queryFn: fetchStats, enabled: !embedded });
  return (
    <div className={`flex flex-col gap-4 ${embedded ? "xl:flex-1 xl:min-h-0" : "xl:h-[calc(100vh-136px)] xl:min-h-[660px]"}`}>
      {embedded ? null : (
        <GreetingBand user={user} meta={stats.data?.last_sync_at ? `${DOT}synced ${formatDateTime(stats.data.last_sync_at)}` : null} />
      )}
      <KpiGrid />
      <VerdictStrip />
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 xl:flex-1 xl:min-h-0 md:[&>section:last-child]:col-span-2 xl:[&>section:last-child]:col-span-1">
        <BestFitJobs />
        <TopOpportunities />
        <HiringCompanies />
      </div>
    </div>
  );
}
