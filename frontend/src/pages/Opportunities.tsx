import { Fragment, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  changeOpportunityStatus,
  fetchDemandStats,
  fetchDemandVelocity,
  fetchOutcomeSummary,
  fetchOpportunities,
  fetchOpportunity,
  fetchOpportunityEvidence,
  outcomesCsvUrl,
  type Opportunity,
  type OpportunityStatus,
  type User,
} from "../api";
import SalesSteps, { SALES_LABELS, SALES_STAGES } from "../components/SalesSteps";
import {
  Badge, Banner, Button, ButtonLink, Card, EmptyState, ErrorState, Icon, inputCls, labelCls, LoadingRows, MiniStat, PageHeader, Pagination,
  selectCls, StatCard, tdCls, thCls,
} from "../components/kit";
import { SourceBadge } from "../components/ui";
import { formatDate, formatDateTime, label, ROLE_FAMILY_LABELS } from "../lib/format";
import { OPP_STATUS } from "../lib/labels";
import CompanyMark from "../components/CompanyMark";

// Agent 4 (Project Trigger Detective): companies whose hiring in one of our skill areas is high or speeding up.

const PAGE_SIZE = 7;
const MIN_HISTORY_DAYS = 28; // below this the queue shows hiring volume, not acceleration (backend settings)
const familyLabel = (f: string) => label(ROLE_FAMILY_LABELS, f);
const STATUS_LABELS = Object.fromEntries(Object.entries(OPP_STATUS).map(([k, v]) => [k, v.label])) as Record<OpportunityStatus, string>;

// Steps a person may take (mirrors TRANSITIONS in backend/app/routes/opportunities.py). Confirm = admins only.
const NEXT: Record<OpportunityStatus, OpportunityStatus[]> = {
  detected: ["buyer_qualification", "rejected"],
  corroborated: ["buyer_qualification", "rejected"],
  prioritized: ["buyer_qualification", "rejected"],
  buyer_qualification: ["confirmed", "nurture", "rejected"],
  nurture: ["buyer_qualification", "rejected"],
  confirmed: [],
  rejected: [],
};
const ACTION_LABELS: Record<OpportunityStatus, string> = {
  detected: "",
  corroborated: "",
  prioritized: "",
  buyer_qualification: "Start qualifying",
  nurture: "Nurture",
  confirmed: "Confirm",
  rejected: "Reject",
};
const STATUS_TABS: { value: string; label: string }[] = [
  { value: "", label: "All open" },
  { value: "prioritized", label: "Prioritized" },
  { value: "corroborated", label: "Corroborated" },
  { value: "detected", label: "Detected" },
  { value: "buyer_qualification", label: "Qualifying" },
  { value: "nurture", label: "Nurture" },
  { value: "confirmed", label: "Confirmed" },
  { value: "rejected", label: "Rejected" },
];

function StatusBadge({ status }: { status: OpportunityStatus }) {
  return <Badge tone={OPP_STATUS[status]?.tone ?? "neutral"}>{STATUS_LABELS[status] ?? status}</Badge>;
}

/** Score out of what is possible today (50: project and relationship signals are not built yet). */
function ScoreCell({ o }: { o: Opportunity }) {
  const parts = `Hiring ${fmt(o.h)} · Offshore fit ${fmt(o.f)}${o.f_provisional ? " (provisional)" : ""} · Source ${fmt(o.c)}`;
  return (
    <span title={parts} className="inline-flex items-baseline gap-1 px-3 py-1.5 rounded-lg bg-brand-soft border border-brand/15 tnum">
      <span className="text-[16px] font-bold text-brand-dark">{fmt(o.score)}</span>
      <span className="text-xs font-medium text-body">/ {o.score_max_now || 50}</span>
    </span>
  );
}

const NEWS_LABELS: Record<string, string> = {
  acquisition: "Acquisition completed",
  leadership_change: "Leadership change",
  material_agreement: "Major agreement signed",
};

const fmt = (n: number | null | undefined) => (n == null ? "—" : String(Math.round(n * 10) / 10));

export default function Opportunities({ user }: { user: User }) {
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const roleFamily = params.get("family") ?? "";
  const company = params.get("company") ?? "";
  const minScore = Number(params.get("min") ?? "0") || 0;
  const includeExcluded = params.get("excluded") === "1";
  const salesStage = params.get("sales") ?? "";
  const page = Math.max(1, Number(params.get("page") ?? "1") || 1);
  const [companyInput, setCompanyInput] = useState(company);
  const [open, setOpen] = useState<number | null>(() => Number(params.get("open")) || null);

  const update = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    if (!("page" in changes)) next.delete("page"); // a new filter starts on page 1
    next.delete("open");
    setParams(next, { replace: true });
  };

  useEffect(() => {
    const t = setTimeout(() => {
      if (companyInput.trim() !== company) update({ company: companyInput.trim() });
    }, 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [companyInput]);

  const stats = useQuery({ queryKey: ["demand-stats"], queryFn: fetchDemandStats });
  const sales = useQuery({ queryKey: ["outcome-summary"], queryFn: fetchOutcomeSummary });
  const sd = sales.data;
  const list = useQuery({
    queryKey: ["opportunities", { status, roleFamily, company, minScore, includeExcluded, salesStage, page }],
    queryFn: () =>
      fetchOpportunities({ status, roleFamily, company, minScore, includeExcluded, salesStage, page, pageSize: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  const s = stats.data;
  const volumeMode = s ? s.snapshot_days < MIN_HISTORY_DAYS : false;
  const openCount = s
    ? ["detected", "corroborated", "prioritized", "buyer_qualification", "nurture"].reduce((n, k) => n + (s.triggers_by_status[k] ?? 0), 0)
    : 0;
  const filtersOn = Boolean(roleFamily || company || minScore || includeExcluded || salesStage);

  return (
    <>
      <PageHeader
        title="Opportunities"
        subtitle={s?.last_recorded_day
          ? `Companies hiring fast in our skill areas (Agent 4) · last recorded ${formatDate(s.last_recorded_day)}`
          : "Companies hiring fast in our skill areas (Agent 4)"}
        actions={user.is_admin ? <ButtonLink href={outcomesCsvUrl()} variant="secondary" icon="download">Export sales steps (CSV)</ButtonLink> : undefined}
      />

      {stats.isError ? <ErrorState error={stats.error} onRetry={() => stats.refetch()} /> : null}
      <section aria-label="Pipeline numbers" className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard tone="dark" icon="trend" label="Open opportunities" loading={stats.isLoading} value={s ? openCount.toLocaleString() : "—"} hint={s ? `${s.triggers_by_status.prioritized ?? 0} prioritized` : undefined} />
        <StatCard icon="layers" label="Unique tech openings" loading={stats.isLoading} value={s?.ledger_openings.toLocaleString() ?? "—"} hint="in the demand ledger" />
        <StatCard icon="building" label="Companies tracked" loading={stats.isLoading} value={s?.companies.toLocaleString() ?? "—"} hint={s ? `${s.companies_on_target_list} on the target list` : undefined} />
        <StatCard icon="clock" label="Days of history" loading={stats.isLoading} value={s?.snapshot_days ?? "—"} hint={s?.snapshot_first_day ? `since ${formatDate(s.snapshot_first_day)}` : undefined} />
      </section>

      {sd ? (
        <Card className="flex flex-col gap-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="m-0 text-base font-bold">Sales steps so far</h2>
            <span className="text-xs text-muted">Whole team, all time</span>
          </div>
          <div className="grid grid-cols-[repeat(auto-fit,minmax(96px,1fr))] gap-4">
            {SALES_STAGES.map((st) => <MiniStat key={st.value} label={st.label} value={sd.by_stage[st.value] ?? 0} />)}
          </div>
          {Object.keys(sd.lost_reasons).length ? (
            <p className="m-0 text-xs text-muted">
              Lost because: {Object.entries(sd.lost_reasons).sort((a, b) => b[1] - a[1]).map(([k, n]) => `${k.replace(/_/g, " ")} ${n}`).join(" · ")}
            </p>
          ) : null}
        </Card>
      ) : null}

      {volumeMode ? (
        <Banner tone="warning">
          <strong>Early days:</strong> Agent 4 has {s?.snapshot_days ?? 0} of {MIN_HISTORY_DAYS} days of history, so scores show
          <strong> hiring volume, not acceleration</strong>. Spikes against a company's usual pace show up after about 4 weeks of daily records.
        </Banner>
      ) : null}


      <Card as="section" aria-label="Filters" className="flex flex-col gap-4">
      <div role="tablist" aria-label="Status" className="flex flex-wrap gap-2">
        {STATUS_TABS.map((t) => {
          const on = status === t.value;
          const n = t.value ? s?.triggers_by_status[t.value] : s ? openCount : undefined;
          return (
            <button key={t.value || "open"} type="button" role="tab" aria-selected={on} onClick={() => update({ status: t.value })}
              className={`inline-flex items-center gap-2 min-h-10 px-4 rounded-xl text-[13px] font-semibold cursor-pointer border ${on ? "bg-brand-soft text-brand border-brand/40" : "bg-white text-body border-line hover:border-brand/40 hover:text-ink"}`}>
              {t.label}
              {n != null ? <span className={`px-1.5 rounded-md text-[11px] tnum ${on ? "bg-white text-brand" : "bg-line-soft text-muted"}`}>{n}</span> : null}
            </button>
          );
        })}
      </div>
        <div className="flex flex-wrap items-end gap-4">
        <div className="flex-[2_1_200px] flex flex-col gap-1.5">
          <label htmlFor="oq" className={labelCls}>Search company</label>
          <input id="oq" type="search" value={companyInput} onChange={(e) => setCompanyInput(e.target.value)} placeholder="e.g. Accenture" className={inputCls} />
        </div>
        <div className="flex-[1_1_180px] flex flex-col gap-1.5">
          <label htmlFor="ofamily" className={labelCls}>Skill area</label>
          <select id="ofamily" value={roleFamily} onChange={(e) => update({ family: e.target.value })} className={selectCls}>
            <option value="">All skill areas</option>
            {Object.entries(ROLE_FAMILY_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </div>
        <div className="flex-[1_1_120px] flex flex-col gap-1.5">
          <label htmlFor="omin" className={labelCls}>Min score</label>
          <select id="omin" value={String(minScore)} onChange={(e) => update({ min: e.target.value === "0" ? "" : e.target.value })} className={selectCls}>
            {[0, 10, 20, 25, 30].map((n) => <option key={n} value={n}>{n ? `${n}+` : "Any"}</option>)}
          </select>
        </div>
        <div className="flex-[1_1_150px] flex flex-col gap-1.5">
          <label htmlFor="osales" className={labelCls}>Sales stage</label>
          <select id="osales" value={salesStage} onChange={(e) => update({ sales: e.target.value })} className={selectCls}>
            <option value="">Any</option>
            <option value="none">Not contacted yet</option>
            <option value="in_progress">In progress</option>
            <option value="placed">Placed</option>
            <option value="lost">Lost</option>
          </select>
        </div>
        <label className="min-h-11 flex items-center gap-2.5 text-sm font-semibold text-body cursor-pointer">
          <input type="checkbox" checked={includeExcluded} onChange={(e) => update({ excluded: e.target.checked ? "1" : "" })} className="w-[18px] h-[18px] accent-[var(--color-brand)]" />
          Show excluded
        </label>
        </div>
      </Card>

      {list.isError ? <ErrorState error={list.error} onRetry={() => list.refetch()} /> : null}
      {list.isLoading ? <Card><LoadingRows rows={8} /></Card> : null}
      {list.data && list.data.items.length === 0 ? (
        <Card padded={false}>
          <EmptyState icon="trend" title="No opportunities match these filters"
            action={filtersOn ? <Button onClick={() => { setCompanyInput(""); update({ family: "", company: "", min: "", excluded: "", sales: "" }); }}>Clear filters</Button> : undefined}>
            New opportunities appear when a company's hiring in one of our skill areas picks up.
          </EmptyState>
        </Card>
      ) : null}

      {list.data && list.data.items.length > 0 ? (
        <Card padded={false} className="overflow-hidden">
          <p className="m-0 px-5 pt-4 pb-3 text-xs text-muted">{list.data.total.toLocaleString()} opportunities · best score first · open a row for evidence, next steps and sales tracking</p>
          <div className="relative overflow-x-auto">
            <table className="w-full min-w-[1040px] border-collapse text-sm">
              <thead>
                <tr>
                  <th scope="col" className={thCls}>Company</th>
                  <th scope="col" className={thCls}>Skill area</th>
                  <th scope="col" className={thCls}>Score</th>
                  <th scope="col" className={`${thCls} text-right`}>New openings (14d)</th>
                  <th scope="col" className={thCls}>Status</th>
                  <th scope="col" className={thCls}>Sales</th>
                  <th scope="col" className={thCls}>Why</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((o) => (
                  <Fragment key={o.id}>
                    <tr className={`align-top cursor-pointer hover:bg-hover ${open === o.id ? "bg-brand-soft/40" : ""}`} onClick={() => setOpen(open === o.id ? null : o.id)}>
                      <td className={tdCls}>
                        <button type="button" aria-expanded={open === o.id} aria-controls={`opp-${o.id}`}
                          onClick={(e) => { e.stopPropagation(); setOpen(open === o.id ? null : o.id); }}
                          className="inline-flex items-center gap-1.5 font-bold text-left text-ink bg-transparent border-0 p-0 min-h-8 cursor-pointer hover:text-brand">
                          <Icon name="chevronDown" size={15} className={`transition-transform ${open === o.id ? "rotate-180" : ""}`} />
                          <CompanyMark name={o.company ?? o.company_key} targetId={o.target_id} size={32} />
                          {o.company ?? o.company_key}
                        </button>
                        <div className="flex flex-wrap gap-1 mt-1 ml-[60px]">
                          {o.demand_kind === "client_demand" ? <Badge>Staffing · client demand</Badge> : null}
                          {o.target_id ? <Link to={`/companies/${o.target_id}`} onClick={(e) => e.stopPropagation()} className="no-underline"><Badge tone="brand">Target list <Icon name="external" size={11} /></Badge></Link> : null}
                          {o.excluded_reason ? <Badge tone="danger">Excluded</Badge> : null}
                        </div>
                      </td>
                      <td className={`${tdCls} whitespace-nowrap font-semibold`}>{familyLabel(o.role_family)}</td>
                      <td className={tdCls}><ScoreCell o={o} /></td>
                      <td className={`${tdCls} text-right tnum`}>
                        <div className="font-bold">{o.recent_openings ?? "—"}</div>
                        <div className="text-xs text-muted">{o.signal_kind === "acceleration" && o.velocity != null ? `×${o.velocity.toFixed(1)} usual pace` : "volume"}</div>
                      </td>
                      <td className={tdCls}><StatusBadge status={o.status} /></td>
                      <td className={`${tdCls} text-xs whitespace-nowrap`}>
                        {o.outcome_stage ? <><div className="font-semibold text-body">{SALES_LABELS[o.outcome_stage]}</div><div className="text-muted">{formatDate(o.outcome_at)}</div></> : <span className="text-muted">—</span>}
                      </td>
                      <td className={`${tdCls} text-xs text-body max-w-[340px]`}>
                        {o.excluded_reason ? <div className="text-danger mb-1">{o.excluded_reason}</div> : null}
                        {o.why ?? "—"}
                      </td>
                    </tr>
                    {open === o.id ? (
                      <tr id={`opp-${o.id}`} className="bg-canvas">
                        <td colSpan={7} className="px-5 py-5 border-b border-line"><OpportunityPanel id={o.id} user={user} /></td>
                      </tr>
                    ) : null}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
          <div className="px-5 py-4 border-t border-line">
            <Pagination page={page} pages={list.data.pages} onPage={(p) => update({ page: String(p) })} summary={`Page ${page} of ${Math.max(1, list.data.pages)}`} />
          </div>
        </Card>
      ) : null}
    </>
  );
}

/** Detail under a row: reason, next step, trend, the openings behind it, likely projects, status change + history. */
function OpportunityPanel({ id, user }: { id: number; user: User }) {
  const detail = useQuery({ queryKey: ["opportunity", id], queryFn: () => fetchOpportunity(id) });
  const evidence = useQuery({ queryKey: ["opportunity-evidence", id], queryFn: () => fetchOpportunityEvidence(id) });
  const d = detail.data;
  const trend = useQuery({
    queryKey: ["demand-velocity", d?.company_key, d?.role_family],
    queryFn: () => fetchDemandVelocity(d!.company_key, d!.role_family, 60),
    enabled: !!d,
  });

  if (detail.isLoading) return <LoadingRows rows={5} />;
  if (detail.isError) return <ErrorState error={detail.error} compact onRetry={() => detail.refetch()} />;
  if (!d) return null;

  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <div className="flex flex-col gap-4 min-w-0">
        <div className="flex flex-col gap-1">
          <span className="text-xs font-semibold uppercase tracking-wide text-muted">Suggested next step</span>
          <p className="m-0 text-sm text-ink">{d.next_action ?? "—"}</p>
        </div>
        {d.signal_note ? <p className="m-0 text-xs text-warning">{d.signal_note}</p> : null}

        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-semibold uppercase tracking-wide text-muted">New openings per day (60 days)</span>
          {trend.data ? <TrendBars series={trend.data.series} /> : trend.isError ? <ErrorState error={trend.error} compact /> : <LoadingRows rows={2} />}
        </div>

        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-semibold uppercase tracking-wide text-muted">
            Openings behind it{evidence.data ? ` (since ${formatDate(evidence.data.since)})` : ""}
          </span>
          {evidence.isLoading ? <LoadingRows rows={3} /> : null}
          {evidence.isError ? <ErrorState error={evidence.error} compact /> : null}
          {evidence.data && evidence.data.openings.length === 0 ? (
            <p className="m-0 text-sm text-muted">No openings in the last 14 days.</p>
          ) : null}
          {evidence.data && evidence.data.openings.length > 0 ? (
            <ul className="m-0 p-0 list-none flex flex-col divide-y divide-line-soft border border-line rounded-xl bg-white max-h-[320px] overflow-auto">
              {evidence.data.openings.map((op) => (
                <li key={op.cluster_key} className="px-3 py-2 flex flex-col gap-1">
                  <div className="flex flex-wrap items-center gap-2">
                    {op.jobs[0] ? (
                      <Link to={`/jobs/${op.jobs[0].id}`} className="text-brand font-semibold text-sm">
                        {op.title ?? op.jobs[0].title ?? "Job"}
                      </Link>
                    ) : op.url ? (
                      // the job was cleaned up here (after 4 days): open the original posting instead
                      <a href={op.url} target="_blank" rel="noreferrer" className="text-brand font-semibold text-sm">
                        {op.title ?? "Original posting"} <Icon name="external" size={12} className="inline" />
                      </a>
                    ) : (
                      <span className="text-sm text-body">{op.title ?? "Job no longer listed"}</span>
                    )}
                    {op.jobs[0] && (op.url ?? op.jobs[0].url) ? (
                      <a href={(op.url ?? op.jobs[0].url) as string} target="_blank" rel="noreferrer" className="text-xs text-muted">
                        original <Icon name="external" size={11} className="inline" />
                      </a>
                    ) : null}
                    {!op.jobs[0] ? <span className="text-xs text-muted">removed here after 4 days</span> : null}
                    {op.offshore_class ? <span className="text-xs text-muted">{op.offshore_class}</span> : null}
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted">
                    {op.sources.map((src) => (
                      <SourceBadge key={src} source={src} />
                    ))}
                    <span>first seen {formatDate(op.first_seen_on)}</span>
                    {op.posting_count && op.posting_count > 1 ? <span>· {op.posting_count} postings</span> : null}
                  </div>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      </div>

      <div className="flex flex-col gap-4 min-w-0">
        <StatusChanger id={d.id} status={d.status} user={user} />

        <SalesSteps
          id={d.id}
          jobs={(evidence.data?.openings ?? [])
            .filter((op) => op.jobs[0])
            .map((op) => ({ id: op.jobs[0].id, title: op.title ?? op.jobs[0].title }))}
        />

        <dl className="m-0 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 text-sm">
          <dt className="text-muted">Score</dt>
          <dd className="m-0">
            {fmt(d.score)} / {d.score_max_now} (hiring {fmt(d.h)}, offshore fit {fmt(d.f)}
            {d.f_provisional ? " provisional" : ""}, source {fmt(d.c)})
          </dd>
          <dt className="text-muted">Company type</dt>
          <dd className="m-0">{d.company_type ?? "—"}</dd>
          <dt className="text-muted">First detected</dt>
          <dd className="m-0">{formatDate(d.first_detected_at)}</dd>
          <dt className="text-muted">History since</dt>
          <dd className="m-0">{formatDate(d.history_start)}</dd>
        </dl>

        {d.signals.some((s) => s.source === "sec_edgar") ? (
          <div className="flex flex-col gap-1.5">
            <span className="text-xs font-semibold uppercase tracking-wide text-muted">Company news (SEC filings)</span>
            <ul className="m-0 pl-4 text-sm flex flex-col gap-1">
              {d.signals
                .filter((s) => s.source === "sec_edgar")
                .map((s, i) => (
                  <li key={i}>
                    {formatDate(s.observed_on)}: {NEWS_LABELS[s.type] ?? s.type.replace(/_/g, " ")}
                    {(s.evidence?.urls ?? []).map((u, j) => (
                      <a key={u} href={u} target="_blank" rel="noreferrer" className="text-brand ml-1.5 text-xs">
                        filing{(s.evidence?.urls ?? []).length > 1 ? ` ${j + 1}` : ""} <Icon name="external" size={11} className="inline" />
                      </a>
                    ))}
                  </li>
                ))}
            </ul>
          </div>
        ) : null}

        {d.skills.length > 0 ? (
          <div className="flex flex-col gap-1.5">
            <span className="text-xs font-semibold uppercase tracking-wide text-muted">Likely projects</span>
            <ul className="m-0 pl-4 text-sm flex flex-col gap-1">
              {d.skills.map((p) => (
                <li key={p.project}>
                  <span className="font-semibold">{p.project}</span>
                  {p.skills.length ? <span className="text-muted">: {p.skills.join(", ")}</span> : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {d.status_history.length > 0 ? (
          <div className="flex flex-col gap-1.5">
            <span className="text-xs font-semibold uppercase tracking-wide text-muted">Status history</span>
            <ol className="m-0 pl-4 text-xs flex flex-col gap-1">
              {d.status_history.map((h, i) => (
                <li key={i}>
                  {formatDateTime(h.at)}: {h.from ? `${STATUS_LABELS[h.from as OpportunityStatus] ?? h.from} → ` : ""}
                  {STATUS_LABELS[h.to as OpportunityStatus] ?? h.to}
                  {h.by_user == null ? " (Agent 4)" : ""}
                  {h.note ? <span className="text-muted"> · {h.note}</span> : null}
                </li>
              ))}
            </ol>
          </div>
        ) : null}
      </div>
    </div>
  );
}

function StatusChanger({ id, status, user }: { id: number; status: OpportunityStatus; user: User }) {
  const qc = useQueryClient();
  const [note, setNote] = useState("");
  const steps = (NEXT[status] ?? []).filter((s) => s !== "confirmed" || user.is_admin);
  const m = useMutation({
    mutationFn: (to: OpportunityStatus) => changeOpportunityStatus(id, to, note.trim()),
    onSuccess: () => {
      setNote("");
      qc.invalidateQueries({ queryKey: ["opportunity", id] });
      qc.invalidateQueries({ queryKey: ["opportunities"] });
      qc.invalidateQueries({ queryKey: ["demand-stats"] });
    },
  });

  return (
    <div className="flex flex-col gap-2.5 p-4 rounded-2xl border border-line bg-white">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-muted">Status</span>
        <StatusBadge status={status} />
      </div>
      {steps.length > 0 ? (
        <>
          <label htmlFor={`note-${id}`} className="sr-only">Note</label>
          <input
            id={`note-${id}`}
            type="text"
            value={note}
            maxLength={2000}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Note (optional), e.g. who you spoke to"
            className={inputCls}
          />
          <div className="flex flex-wrap gap-2">
            {steps.map((to) => (
              <Button
                key={to}
                size="sm"
                variant={to === "rejected" ? "danger" : "primary"}
                disabled={m.isPending}
                onClick={() => {
                  if (to === "rejected" && !window.confirm("Reject this opportunity? Rejected opportunities cannot be reopened.")) return;
                  if (to === "confirmed" && !window.confirm("Confirm this opportunity?")) return;
                  m.mutate(to);
                }}
              >
                {ACTION_LABELS[to]}
              </Button>
            ))}
          </div>
          {status === "buyer_qualification" && !user.is_admin ? (
            <p className="m-0 text-xs text-muted">Only an admin can confirm.</p>
          ) : null}
        </>
      ) : (
        <p className="m-0 text-xs text-muted">No further steps.</p>
      )}
      {m.isError ? (
        <p role="alert" className="m-0 text-xs text-danger">
          {m.error instanceof Error ? m.error.message : String(m.error)}
        </p>
      ) : null}
    </div>
  );
}

/** Small bar chart of new openings per day; days before the history started are left blank. */
function TrendBars({ series }: { series: { day: string; new_openings: number }[] }) {
  const max = Math.max(1, ...series.map((p) => p.new_openings));
  const total = series.reduce((n, p) => n + p.new_openings, 0);
  const w = 6;
  const gap = 2;
  const h = 56;
  return (
    <figure className="m-0 flex flex-col gap-1">
      <svg
        role="img"
        aria-label={`${total} new openings in ${series.length} days, at most ${max} in a day`}
        width="100%"
        viewBox={`0 0 ${series.length * (w + gap)} ${h}`}
        preserveAspectRatio="none"
        className="h-14 bg-white border border-line rounded-lg"
      >
        {series.map((p, i) => {
          const bh = p.new_openings ? Math.max(2, (p.new_openings / max) * (h - 4)) : 0;
          return (
            <rect key={p.day} x={i * (w + gap)} y={h - bh} width={w} height={bh} rx={1} className="fill-brand">
              <title>
                {formatDate(p.day)}: {p.new_openings}
              </title>
            </rect>
          );
        })}
      </svg>
      <figcaption className="flex justify-between text-[11px] text-muted">
        <span>{formatDate(series[0]?.day)}</span>
        <span>
          {total} new · max {max}/day
        </span>
        <span>{formatDate(series[series.length - 1]?.day)}</span>
      </figcaption>
    </figure>
  );
}
