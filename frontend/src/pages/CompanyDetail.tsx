import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import {
  fetchCompanyOutcomes, fetchDemandVelocity, fetchJobs, fetchOpportunities, fetchTargetContacts, fetchTargets, type Opportunity, type Target,
} from "../api";
import { ContactList } from "../components/ContactVendor";
import { EligibilityBadge } from "../components/Eligibility";
import {
  Badge, ButtonLink, Card, CardHeader, EmptyState, ErrorState, KeyValue, LoadingRows, SectionLink, Segmented,
} from "../components/kit";
import { BarSeries } from "../components/kit/charts";
import { SourceBadge } from "../components/ui";
import { formatDate, formatDateTime, label, locationText, ROLE_FAMILY_LABELS, timeAgo } from "../lib/format";
import { OPP_STATUS } from "../lib/labels";
import CompanyMark from "../components/CompanyMark";

const TYPE_LABELS: Record<string, string> = { end_client: "End client", staffing_vendor: "Staffing vendor", system_integrator: "System integrator", msp: "MSP" };
const STAGE_LABELS: Record<string, string> = { contacted: "Contacted", reply: "Reply", meeting: "Meeting", submitted: "Submitted", interview: "Interview", placed: "Placed", lost: "Lost" };

/** H/F/C/P/R parts of the demand score, as the backend sends them (out of the current 50 maximum). */
export function ScoreBreakdown({ o }: { o: Opportunity }) {
  // Scoring v1: P (projects) and R (relationship) are not built yet and are always 0, so the maximum is 50.
  const parts: [string, number | null][] = [["Hiring strength (H)", o.h], ["Offshore fit (F)", o.f], ["Credibility & freshness (C)", o.c], ["Projects (P) · not built yet", o.p], ["Relationship (R) · not built yet", o.r]];
  const max = Math.max(1, ...parts.map((p) => p[1] ?? 0));
  return (
    <ul className="m-0 p-0 list-none flex flex-col gap-2">
      {parts.map(([k, v]) => (
        <li key={k} className="grid grid-cols-[minmax(150px,210px)_1fr_44px] items-center gap-3 text-[13px]">
          <span className="text-body truncate">{k}{k.startsWith("Offshore") && o.f_provisional ? " · provisional" : ""}</span>
          <span className="h-2 rounded-full bg-line-soft overflow-hidden"><span className="block h-full rounded-full bg-brand" style={{ width: `${((v ?? 0) / max) * 100}%` }} /></span>
          <span className="text-right font-bold tnum">{v != null ? v.toFixed(1) : "—"}</span>
        </li>
      ))}
    </ul>
  );
}

function Velocity({ companyKey, roleFamily }: { companyKey: string; roleFamily: string }) {
  const q = useQuery({ queryKey: ["velocity", companyKey, roleFamily, 60], queryFn: () => fetchDemandVelocity(companyKey, roleFamily, 60) });
  if (q.isLoading) return <LoadingRows rows={4} />;
  if (q.isError) return <ErrorState error={q.error} compact />;
  const s = q.data?.series ?? [];
  // Weekly totals read better than 60 thin daily bars.
  const weeks: { label: string; value: number }[] = [];
  for (let i = s.length % 7; i < s.length; i += 7) {
    const chunk = s.slice(i, i + 7);
    weeks.push({ label: new Date(chunk[0].day + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short" }), value: chunk.reduce((a, b) => a + b.new_openings, 0) });
  }
  const total = s.reduce((a, b) => a + b.new_openings, 0);
  return (
    <div className="flex flex-col gap-2">
      <p className="m-0 text-[13px] text-muted">{total} new openings in the last 60 days{q.data?.history_start ? ` · history since ${formatDate(q.data.history_start)}` : ""}</p>
      {weeks.length ? <BarSeries data={weeks} height={150} label={`New ${label(ROLE_FAMILY_LABELS, roleFamily)} openings per week`} /> : <p className="m-0 text-sm text-muted">No openings recorded yet.</p>}
    </div>
  );
}

function OpportunitiesSection({ t }: { t: Target }) {
  const q = useQuery({ queryKey: ["opportunities", { company: t.name }], queryFn: () => fetchOpportunities({ company: t.name, page: 1, pageSize: 50 }) });
  // The API matches "part of the name": keep only this company's rows.
  const items = (q.data?.items ?? []).filter((o) => (o.company ?? "").toLowerCase() === t.name.toLowerCase() || o.target_id === t.id);
  const [pick, setPick] = useState<number | null>(null);
  const sel = items.find((o) => o.id === pick) ?? items[0];
  const outcomes = useQuery({
    queryKey: ["company-outcomes", sel?.company_key],
    queryFn: () => fetchCompanyOutcomes(sel!.company_key),
    enabled: Boolean(sel?.company_key),
  });
  return (
    <>
      <Card className="flex flex-col gap-4">
        <CardHeader title="Opportunities" subtitle="Skill areas where this company is hiring fast (Agent 4)" action={<SectionLink to="/opportunities">Pipeline</SectionLink>} />
        {q.isLoading ? <LoadingRows rows={3} /> : null}
        {q.isError ? <ErrorState error={q.error} compact /> : null}
        {q.data && items.length === 0 ? <p className="m-0 text-sm text-muted">No open opportunity for this company right now.</p> : null}
        {items.length > 1 ? (
          <Segmented label="Skill area" value={String(sel?.id)} onChange={(v) => setPick(Number(v))}
            options={items.map((o) => ({ value: String(o.id), label: label(ROLE_FAMILY_LABELS, o.role_family) }))} />
        ) : null}
        {sel ? (
          <div className="grid grid-cols-1 lg:grid-cols-[260px_minmax(0,1fr)] gap-5">
            <div className="flex flex-col gap-3">
              <div className="rounded-2xl zv-hero border border-line text-ink p-4 flex flex-col gap-1">
                <span className="text-xs text-body">Demand score · {label(ROLE_FAMILY_LABELS, sel.role_family)}</span>
                <span className="text-3xl font-bold tnum">{sel.score != null ? sel.score.toFixed(1) : "—"}<span className="text-base text-muted"> / {sel.score_max_now}</span></span>
                <span className="text-xs text-muted">{sel.signal_kind === "volume" ? "Hiring volume" : "Hiring acceleration"}{sel.recent_openings != null ? ` · ${sel.recent_openings} new in 14 days` : ""}</span>
              </div>
              <div className="flex flex-wrap gap-2 items-center">
                <Badge tone={OPP_STATUS[sel.status]?.tone ?? "neutral"}>{OPP_STATUS[sel.status]?.label ?? sel.status}</Badge>
                {sel.outcome_stage ? <Badge tone="info">Sales: {STAGE_LABELS[sel.outcome_stage] ?? sel.outcome_stage}</Badge> : null}
              </div>
              {sel.why ? <p className="m-0 text-sm text-body">{sel.why}</p> : null}
              {sel.next_action ? <p className="m-0 text-sm"><strong>Next:</strong> {sel.next_action}</p> : null}
              <ButtonLink to={`/opportunities?open=${sel.id}`} variant="primary" iconRight="arrowRight" size="sm">Work this opportunity</ButtonLink>
            </div>
            <div className="flex flex-col gap-4 min-w-0">
              <ScoreBreakdown o={sel} />
              <Velocity companyKey={sel.company_key} roleFamily={sel.role_family} />
            </div>
          </div>
        ) : null}
      </Card>
      {sel ? (
        <Card padded={false}>
          <div className="p-5 sm:p-6 pb-3"><CardHeader title="Sales history" subtitle="Every step the team logged with this company" /></div>
          {outcomes.isLoading ? <div className="px-6 pb-6"><LoadingRows rows={3} /></div> : null}
          {outcomes.isError ? <div className="px-6 pb-6"><ErrorState error={outcomes.error} compact /></div> : null}
          {outcomes.data && outcomes.data.items.length === 0 ? <EmptyState icon="activity" title="No sales steps logged yet">Log them from the opportunity.</EmptyState> : null}
          <ol className="m-0 p-0 list-none">
            {outcomes.data?.items.map((o) => (
              <li key={o.id} className="flex flex-wrap items-center gap-3 px-5 sm:px-6 py-3 border-t border-line-soft text-sm">
                <Badge tone={o.stage === "lost" ? "danger" : o.stage === "placed" ? "success" : "brand"}>{STAGE_LABELS[o.stage] ?? o.stage}</Badge>
                <span className="font-semibold">{o.role_family ? label(ROLE_FAMILY_LABELS, o.role_family) : "—"}</span>
                {o.candidates ? <span className="text-muted">{o.candidates} profile{o.candidates > 1 ? "s" : ""}</span> : null}
                {o.note ? <span className="text-body flex-1 min-w-[200px]">{o.note}</span> : <span className="flex-1" />}
                <span className="text-xs text-muted">{formatDate(o.happened_on)}</span>
              </li>
            ))}
          </ol>
        </Card>
      ) : null}
    </>
  );
}

function OpenJobs({ t }: { t: Target }) {
  const name = t.board_company || t.name;
  const q = useQuery({ queryKey: ["jobs", "company", name], queryFn: () => fetchJobs({ q: name, unique: true, page: 1, pageSize: 8 }) });
  return (
    <Card padded={false}>
      <div className="p-5 sm:p-6 pb-3">
        <CardHeader title="Open jobs" subtitle={q.data ? `${q.data.total.toLocaleString()} matching "${name}" (one per opening)` : undefined}
          action={<SectionLink to={`/jobs?q=${encodeURIComponent(name)}&unique=1`}>All in Job Explorer</SectionLink>} />
      </div>
      {q.isLoading ? <div className="px-6 pb-6"><LoadingRows rows={4} /></div> : null}
      {q.isError ? <div className="px-6 pb-6"><ErrorState error={q.error} compact /></div> : null}
      {q.data && q.data.items.length === 0 ? <EmptyState icon="briefcase" title="No open jobs found" /> : null}
      <ul className="m-0 p-0 list-none">
        {q.data?.items.map((j) => (
          <li key={j.id} className="border-t border-line-soft">
            <Link to={`/jobs/${j.id}`} className="flex flex-wrap items-center gap-3 px-5 sm:px-6 py-3 no-underline text-ink hover:bg-hover">
              <span className="flex-[1_1_260px] min-w-0">
                <span className="block font-semibold truncate">{j.title ?? "(no title)"}</span>
                <span className="block text-xs text-muted truncate">{locationText(j.location_raw, j.countries_allowed)}{j.company && j.company !== t.name ? ` · ${j.company}` : ""}</span>
              </span>
              <EligibilityBadge label={j.eligibility} />
              <span className="text-xs text-muted w-[86px] text-right">{timeAgo(j.posted_at)}</span>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Contacts({ t }: { t: Target }) {
  const q = useQuery({ queryKey: ["target-contacts", t.id], queryFn: () => fetchTargetContacts(t.id), staleTime: 5 * 60_000 });
  return (
    <Card className="flex flex-col gap-3">
      <CardHeader title="People to contact" subtitle="From the contact sheet, best channel first" />
      {q.isLoading ? <LoadingRows rows={3} /> : null}
      {q.isError ? <ErrorState error={q.error} compact /> : null}
      {q.data && q.data.length === 0 ? <p className="m-0 text-sm text-muted">No contacts on file for this company.</p> : null}
      {q.data && q.data.length ? <div className="max-h-[440px] overflow-auto -mx-2"><ContactList contacts={q.data} /></div> : null}
    </Card>
  );
}

/** Company intelligence: everything we know about one target company, from existing endpoints only. */
export default function CompanyDetail() {
  const { id = "" } = useParams();
  const targets = useQuery({ queryKey: ["targets", { all: true }], queryFn: () => fetchTargets({}), staleTime: 5 * 60_000 });
  const t = targets.data?.find((x) => String(x.id) === id);

  return (
    <>
      <ButtonLink to="/targets" variant="ghost" icon="arrowLeft" className="self-start -ml-2">All companies</ButtonLink>
      {targets.isLoading ? <Card><LoadingRows rows={6} /></Card> : null}
      {targets.isError ? <ErrorState error={targets.error} onRetry={() => targets.refetch()} /> : null}
      {targets.data && !t ? <Card padded={false}><EmptyState icon="building" title="Company not found" action={<ButtonLink to="/targets" variant="primary">Back to companies</ButtonLink>}>It may have been removed from the target list.</EmptyState></Card> : null}
      {t ? (
        <>
          <header className="rounded-3xl zv-hero border border-line text-ink p-6 sm:p-7 flex flex-col gap-5">
            <div className="flex flex-wrap items-start gap-4">
              <CompanyMark name={t.name} website={t.website} targetId={t.id} size={60} />
              <div className="flex-1 min-w-[240px]">
                <h1 className="m-0 text-[28px] sm:text-[32px] font-bold tracking-tight">{t.name}</h1>
                <p className="m-0 mt-1 text-sm text-body">
                  {TYPE_LABELS[t.company_type ?? ""] ?? t.company_type ?? "Company"}{t.industry ? ` · ${t.industry}` : ""}{t.priority ? ` · Priority ${t.priority}` : ""}
                </p>
                {t.tech_domains ? <p className="m-0 mt-2 text-[13px] text-muted">Tech: {t.tech_domains}</p> : null}
              </div>
              <div className="flex flex-wrap gap-2">
                {t.website ? <ButtonLink href={t.website} variant="secondary" iconRight="external">Website</ButtonLink> : null}
                {t.career_url ? <ButtonLink href={t.career_url} variant="primary" iconRight="external">Careers page</ButtonLink> : null}
              </div>
            </div>
            <dl className="m-0 grid grid-cols-2 md:grid-cols-4 gap-px bg-line rounded-2xl overflow-hidden">
              {[
                ["Open jobs", t.jobs_total.toLocaleString()], ["Posted, last 7 days", t.jobs_7d.toLocaleString()],
                ["Posted, last 2 days", t.jobs_2d.toLocaleString()], ["Contacts on file", String(t.contacts ?? 0)],
              ].map(([k, v]) => (
                <div key={k} className="bg-white px-4 py-3"><dt className="text-xs text-muted">{k}</dt><dd className="m-0 text-2xl font-bold tnum">{v}</dd></div>
              ))}
            </dl>
          </header>

          <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_380px] gap-4 items-start">
            <div className="flex flex-col gap-4 min-w-0">
              <OpportunitiesSection t={t} />
              <OpenJobs t={t} />
            </div>
            <aside className="flex flex-col gap-4 min-w-0">
              <Card className="flex flex-col gap-3">
                <CardHeader title="Attributes" />
                <KeyValue cols={2} items={[
                  { k: "ATS", v: t.ats_provider ? <span className="inline-flex flex-col gap-1 items-start"><SourceBadge source={t.ats_provider} /><span className="text-xs text-muted">{t.ats_slug} · match {t.ats_match}</span></span> : (t.career_ats ? `Careers site: ${t.career_ats}` : "No board found") },
                  { k: "Last posted", v: t.last_posted_at ? timeAgo(t.last_posted_at) : "—" },
                  { k: "Top roles", v: t.top_titles ?? "—" },
                  { k: "Job sources", v: t.job_sources ?? "—" },
                  { k: "Expertise", v: t.expertise ?? "—" },
                  { k: "Lists", v: t.lists ?? "—" },
                ]} />
                <p className="m-0 text-xs text-muted">Matched {formatDateTime(t.matched_at)}{t.ats_note ? ` · ${t.ats_note}` : ""}</p>
              </Card>
              <Contacts t={t} />
              <ButtonLink to={`/jobs?q=${encodeURIComponent(t.board_company || t.name)}`} variant="secondary" icon="search">Search all jobs for {t.name}</ButtonLink>
            </aside>
          </div>
        </>
      ) : null}
    </>
  );
}
