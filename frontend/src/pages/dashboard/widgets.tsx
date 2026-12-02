/** Dashboard building blocks. Each one loads its own data from an existing endpoint and handles its own states. */
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { fetchIntelFacets, fetchJobs, fetchOpportunities, fetchOutcomeSummary, fetchOutlookTrends, fetchTargets, type SalesStage } from "../../api";
import { Badge, Card, CardHeader, EmptyState, ErrorState, LetterTile, LoadingRows, SectionLink } from "../../components/kit";
import { BarSeries, SegmentBar } from "../../components/kit/charts";
import { label as labelOf, locationText, ROLE_FAMILY_LABELS, timeAgo } from "../../lib/format";
import { ELIGIBILITY_COLOR, ELIGIBILITY_ORDER, eligibilityTone, OPP_STATUS } from "../../lib/labels";

const shortWeek = (iso: string) => new Date(iso + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short" });

/** Total new tech openings per week (sum of all skill areas). Weeks the data-health check rejects are shown grey. */
export function WeeklyOpeningsCard({ link = true }: { link?: boolean }) {
  const q = useQuery({ queryKey: ["outlook-trends", 12], queryFn: () => fetchOutlookTrends(12), staleTime: 10 * 60_000 });
  const t = q.data;
  const series = t
    ? t.weeks.map((w, i) => {
        const vals = t.families.map((f) => f.weeks[i]?.new_openings);
        const ok = w.ok && vals.every((v) => v != null);
        return { label: shortWeek(w.week), value: ok ? vals.reduce<number>((a, b) => a + (b ?? 0), 0) : null, muted: !ok };
      })
    : [];
  const counted = series.filter((s) => s.value != null);
  const last = counted[counted.length - 1]?.value ?? null;
  const prev = counted[counted.length - 2]?.value ?? null;
  const change = last != null && prev ? Math.round(((last - prev) / prev) * 100) : null;
  return (
    <Card className="flex flex-col gap-4">
      <CardHeader
        title="New tech openings per week"
        subtitle="All skill areas. Grey weeks had gaps in the data and are not counted."
        action={link ? <SectionLink to="/outlook">Market Intelligence</SectionLink> : undefined}
      />
      {q.isLoading ? <LoadingRows rows={5} /> : null}
      {q.isError ? <ErrorState error={q.error} compact onRetry={() => q.refetch()} /> : null}
      {t && series.length === 0 ? <EmptyState icon="chart" title="No weekly data yet">Trends appear once a few weeks have been recorded.</EmptyState> : null}
      {series.length > 0 ? (
        <>
          <div className="flex items-baseline gap-3">
            <span className="text-3xl font-bold tnum">{last != null ? last.toLocaleString() : "—"}</span>
            <span className="text-[13px] text-muted">last counted week</span>
            {change != null ? <Badge tone={change >= 0 ? "success" : "danger"}>{change >= 0 ? "▲" : "▼"} {Math.abs(change)}% vs week before</Badge> : null}
          </div>
          <BarSeries data={series} label="New tech openings per week, last 12 weeks" />
        </>
      ) : null}
    </Card>
  );
}

/** India-delivery eligibility mix of all assessed jobs (Agent 3 facet counts). */
export function EligibilityMixCard() {
  const q = useQuery({ queryKey: ["intel-facets"], queryFn: fetchIntelFacets, staleTime: 10 * 60_000, retry: false });
  const counts = new Map((q.data?.eligibility ?? []).map((e) => [e.name, e.count]));
  const items = ELIGIBILITY_ORDER.map((k) => ({ key: k, label: k, value: counts.get(k) ?? 0, color: ELIGIBILITY_COLOR[k] }));
  return (
    <Card className="flex flex-col gap-4">
      <CardHeader title="Can we deliver from India?" subtitle="Agent 3 verdict on every assessed job" action={<SectionLink to="/jobs?elig=Eligible%2CLikely">Eligible + Likely jobs</SectionLink>} />
      {q.isLoading ? <LoadingRows rows={4} /> : null}
      {q.isError ? <ErrorState error={q.error} compact /> : null}
      {q.data ? (q.data.eligibility?.length ? <SegmentBar items={items} label="India eligibility mix" /> : <p className="m-0 text-sm text-muted">No jobs have been assessed yet.</p>) : null}
    </Card>
  );
}

/** The freshest jobs we can most likely deliver: Eligible or Likely, last 2 days, one posting per opening. */
export function BestFitJobsCard() {
  const q = useQuery({
    queryKey: ["jobs", "dash-bestfit"],
    queryFn: () => fetchJobs({ eligibility: "Eligible,Likely", postedDays: 2, unique: true, page: 1, pageSize: 6 }),
  });
  return (
    <Card padded={false} className="flex flex-col">
      <div className="p-5 sm:p-6 pb-3 sm:pb-3">
        <CardHeader
          title="Best-fit jobs, last 2 days"
          subtitle={q.data ? `${q.data.total.toLocaleString()} Eligible or Likely openings` : "Eligible or Likely for delivery from India"}
          action={<SectionLink to="/jobs?elig=Eligible%2CLikely&posted=2&unique=1">See all</SectionLink>}
        />
      </div>
      {q.isLoading ? <div className="px-6 pb-6"><LoadingRows rows={5} /></div> : null}
      {q.isError ? <div className="px-6 pb-6"><ErrorState error={q.error} compact onRetry={() => q.refetch()} /></div> : null}
      {q.data && q.data.items.length === 0 ? <EmptyState icon="briefcase" title="No best-fit jobs in the last 2 days">Try the Job Explorer with a wider date range.</EmptyState> : null}
      <ul className="m-0 p-0 list-none">
        {q.data?.items.map((j) => (
          <li key={j.id} className="border-t border-line-soft">
            <Link to={`/jobs/${j.id}`} className="flex items-center gap-3 px-5 sm:px-6 py-3 no-underline text-ink hover:bg-hover">
              <LetterTile name={j.company} size={36} />
              <span className="flex-1 min-w-0">
                <span className="block font-semibold text-[14px] truncate">{j.title ?? "(no title)"}</span>
                <span className="block text-xs text-muted truncate">{j.company ?? "Company not given"} · {locationText(j.location_raw, j.countries_allowed)}</span>
              </span>
              {j.eligibility ? <Badge tone={eligibilityTone(j.eligibility)} dot className="hidden sm:inline-flex">{j.eligibility}</Badge> : null}
              <span className="text-xs text-muted w-[86px] text-right shrink-0">{timeAgo(j.posted_at)}</span>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** Highest-scoring open opportunities (Agent 4 queue). */
export function TopOpportunitiesCard() {
  const q = useQuery({ queryKey: ["opportunities", "dash-top"], queryFn: () => fetchOpportunities({ page: 1, pageSize: 5 }) });
  return (
    <Card padded={false} className="flex flex-col">
      <div className="p-5 sm:p-6 pb-3 sm:pb-3">
        <CardHeader title="Top opportunities" subtitle="Companies hiring fast in a skill area we deliver" action={<SectionLink to="/opportunities">Pipeline</SectionLink>} />
      </div>
      {q.isLoading ? <div className="px-6 pb-6"><LoadingRows rows={4} /></div> : null}
      {q.isError ? <div className="px-6 pb-6"><ErrorState error={q.error} compact /></div> : null}
      {q.data && q.data.items.length === 0 ? <EmptyState icon="trend" title="No open opportunities">New ones appear when a company's hiring picks up.</EmptyState> : null}
      <ul className="m-0 p-0 list-none">
        {q.data?.items.map((o) => (
          <li key={o.id} className="border-t border-line-soft">
            <Link to={`/opportunities?open=${o.id}`} className="flex items-center gap-3 px-5 sm:px-6 py-3 no-underline text-ink hover:bg-hover">
              <span className="w-12 h-10 shrink-0 rounded-xl bg-forest text-lime font-bold tnum flex items-center justify-center text-sm">
                {o.score != null ? o.score.toFixed(1) : "—"}
              </span>
              <span className="flex-1 min-w-0">
                <span className="block font-semibold text-[14px] truncate">{o.company ?? o.company_key}</span>
                <span className="block text-xs text-muted truncate">{labelOf(ROLE_FAMILY_LABELS, o.role_family)}{o.recent_openings != null ? ` · ${o.recent_openings} new in 14 days` : ""}</span>
              </span>
              <Badge tone={OPP_STATUS[o.status]?.tone ?? "neutral"}>{OPP_STATUS[o.status]?.label ?? o.status}</Badge>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

const STAGES: { key: SalesStage; label: string }[] = [
  { key: "contacted", label: "Contacted" }, { key: "reply", label: "Reply" }, { key: "meeting", label: "Meeting" },
  { key: "submitted", label: "Submitted" }, { key: "interview", label: "Interview" }, { key: "placed", label: "Placed" },
];

/** Team sales steps logged on opportunities (all users), as a simple funnel. */
export function SalesFunnelCard() {
  const q = useQuery({ queryKey: ["outcome-summary"], queryFn: fetchOutcomeSummary });
  const by = q.data?.by_stage;
  const max = Math.max(1, ...STAGES.map((s) => by?.[s.key] ?? 0));
  const total = STAGES.reduce((a, s) => a + (by?.[s.key] ?? 0), 0) + (by?.lost ?? 0);
  return (
    <Card className="flex flex-col gap-4">
      <CardHeader title="Sales steps logged" subtitle="Whole team, all time" />
      {q.isLoading ? <LoadingRows rows={4} /> : null}
      {q.isError ? <ErrorState error={q.error} compact /> : null}
      {by && total === 0 ? <p className="m-0 text-sm text-muted">No sales steps logged yet. Add them from an opportunity.</p> : null}
      {by && total > 0 ? (
        <ul className="m-0 p-0 list-none flex flex-col gap-2.5">
          {STAGES.map((s) => (
            <li key={s.key} className="grid grid-cols-[92px_1fr_40px] items-center gap-3 text-[13px]">
              <span className="font-semibold text-body">{s.label}</span>
              <span className="h-2 rounded-full bg-line-soft overflow-hidden"><span className="block h-full rounded-full bg-brand" style={{ width: `${((by[s.key] ?? 0) / max) * 100}%` }} /></span>
              <span className="text-right font-bold tnum">{by[s.key] ?? 0}</span>
            </li>
          ))}
          <li className="text-xs text-muted pt-1">Lost: {by.lost ?? 0}</li>
        </ul>
      ) : null}
    </Card>
  );
}

/** Target companies with the most jobs posted in the last 7 days. */
export function HiringCompaniesCard() {
  const q = useQuery({ queryKey: ["targets", { hiring: true }], queryFn: () => fetchTargets({ hiring: true }) });
  const top = [...(q.data ?? [])].sort((a, b) => b.jobs_7d - a.jobs_7d).slice(0, 6);
  return (
    <Card padded={false} className="flex flex-col">
      <div className="p-5 sm:p-6 pb-3 sm:pb-3">
        <CardHeader title="Target companies hiring now" subtitle="Most jobs posted in the last 7 days" action={<SectionLink to="/targets?hiring=1">All companies</SectionLink>} />
      </div>
      {q.isLoading ? <div className="px-6 pb-6"><LoadingRows rows={4} /></div> : null}
      {q.isError ? <div className="px-6 pb-6"><ErrorState error={q.error} compact /></div> : null}
      {q.data && top.length === 0 ? <EmptyState icon="building" title="No target company posted this week" /> : null}
      <ul className="m-0 p-0 list-none">
        {top.map((t) => (
          <li key={t.id} className="border-t border-line-soft">
            <Link to={`/companies/${t.id}`} className="flex items-center gap-3 px-5 sm:px-6 py-3 no-underline text-ink hover:bg-hover">
              <LetterTile name={t.name} size={36} dark={false} />
              <span className="flex-1 min-w-0">
                <span className="block font-semibold text-[14px] truncate">{t.name}</span>
                <span className="block text-xs text-muted truncate">{t.top_titles?.split(";")[0] ?? "—"}</span>
              </span>
              <span className="text-right">
                <span className="block font-bold tnum">{t.jobs_7d}</span>
                <span className="block text-[11px] text-muted">this week</span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** Skill areas moving the most (last 4 weeks vs the 4 before), from the outlook trends. */
export function MomentumCard() {
  const q = useQuery({ queryKey: ["outlook-trends", 12], queryFn: () => fetchOutlookTrends(12), staleTime: 10 * 60_000 });
  const rows = (q.data?.families ?? [])
    .filter((f) => f.direction?.change_pct != null)
    .sort((a, b) => Math.abs(b.direction!.change_pct!) - Math.abs(a.direction!.change_pct!))
    .slice(0, 5);
  return (
    <Card className="flex flex-col gap-3">
      <CardHeader title="Skill areas on the move" subtitle="Last 4 weeks vs the 4 before" />
      {q.isLoading ? <LoadingRows rows={4} /> : null}
      {q.isError ? <ErrorState error={q.error} compact /> : null}
      {q.data && rows.length === 0 ? <p className="m-0 text-sm text-muted">{q.data.note ?? "Not enough history to compare yet."}</p> : null}
      <ul className="m-0 p-0 list-none flex flex-col">
        {rows.map((f) => {
          const pct = f.direction!.change_pct!;
          return (
            <li key={f.role_family} className="flex items-center justify-between gap-3 py-2 border-b border-line-soft last:border-b-0 text-sm">
              <Link to={`/jobs?role=${f.role_family}`} className="font-semibold text-ink no-underline hover:text-brand truncate">{f.label}</Link>
              <Badge tone={pct > 0 ? "success" : pct < 0 ? "danger" : "neutral"}>{pct > 0 ? "▲" : pct < 0 ? "▼" : "•"} {Math.abs(pct)}%</Badge>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}
