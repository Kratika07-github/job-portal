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
  fetchCommandCenter,
  fetchOpportunityEvidence,
  fetchOpportunityOwners,
  fetchRequirements,
  outcomesCsvUrl,
  type Opportunity,
  type OpportunityStatus,
  type User,
} from "../api";
import RequirementForm from "../components/RequirementForm";
import SalesSteps, { SALES_LABELS, SALES_STAGES } from "../components/SalesSteps";
import { RequirementStatusBadge } from "./Requirements";
import { Card, Chip, ErrorBox, Loading, PageHeader, SourceBadge } from "../components/ui";
import { formatDate, formatDateTime } from "../lib/format";
import { FAMILY_LABELS, familyLabel, RELATIONSHIP_LABELS } from "../lib/labels";

// Agent 4 (Project Trigger Detective): companies whose hiring in one of our skill areas is high or speeding up.

const PAGE_SIZE = 25;
const MIN_HISTORY_DAYS = 28; // below this the queue shows hiring volume, not acceleration (backend settings)


const STATUS_LABELS: Record<OpportunityStatus, string> = {
  detected: "Detected",
  corroborated: "Corroborated (hiring + news)",
  prioritized: "Prioritized",
  buyer_qualification: "Qualifying",
  nurture: "Nurture",
  confirmed: "Confirmed",
  rejected: "Rejected",
};
const STATUS_TONES: Record<OpportunityStatus, string> = {
  detected: "bg-[#F2F4F7] text-body",
  corroborated: "bg-[#F4EBFF] text-[#5B21B6]",
  prioritized: "bg-brand-soft text-brand-dark",
  buyer_qualification: "bg-[#FFF4E5] text-[#7A4B00]",
  nurture: "bg-[#EEF6F2] text-[#2D4A3E]",
  confirmed: "bg-[#E7F6EC] text-[#11692F]",
  rejected: "bg-[#FEF3F2] text-[#B42318]",
};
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
const STATUS_FILTERS: { value: string; label: string }[] = [
  { value: "", label: "All open" },
  { value: "prioritized", label: "Prioritized" },
  { value: "detected", label: "Detected" },
  { value: "buyer_qualification", label: "Qualifying" },
  { value: "nurture", label: "Nurture" },
  { value: "confirmed", label: "Confirmed" },
  { value: "rejected", label: "Rejected" },
];

function StatusBadge({ status }: { status: OpportunityStatus }) {
  return (
    <span className={`inline-block px-2.5 py-0.5 rounded-full text-xs font-semibold whitespace-nowrap ${STATUS_TONES[status] ?? STATUS_TONES.detected}`}>
      {STATUS_LABELS[status] ?? status}
    </span>
  );
}

/** One labelled select of the "More filters" row. */
function MoreSelect({
  id,
  label,
  value,
  onChange,
  options,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: [string, string][];
}) {
  return (
    <div className="flex-[1_1_170px] flex flex-col gap-1.5">
      <label htmlFor={id} className="text-[13px] font-medium text-body">
        {label}
      </label>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)} className="min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white">
        {options.map(([v, l]) => (
          <option key={v || "any"} value={v}>
            {l}
          </option>
        ))}
      </select>
    </div>
  );
}

function MiniStat({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs text-muted font-medium">{label}</span>
      <span className="font-display text-2xl font-semibold">{value}</span>
      {hint ? <span className="text-xs text-muted">{hint}</span> : null}
    </div>
  );
}

/** Score out of what is possible today (100 with a news source on, else 70). */
function ScoreCell({ o }: { o: Opportunity }) {
  const max = o.score_max_now || 70;
  const pct = Math.max(0, Math.min(100, ((o.score ?? 0) / max) * 100));
  const parts = `Hiring ${fmt(o.h)} · Project news ${fmt(o.p)} · Relationship ${fmt(o.r)} · Offshore fit ${fmt(o.f)}${o.f_provisional ? " (provisional)" : ""} · Source ${fmt(o.c)}`;
  return (
    <div className="flex flex-col gap-1 min-w-[90px]" title={parts}>
      <span className="tabular-nums font-semibold">
        {fmt(o.score)} <span className="text-xs text-muted font-normal">/ {max}</span>
      </span>
      <span aria-hidden="true" className="h-1.5 w-full rounded-full bg-line-soft overflow-hidden">
        <span className="block h-full bg-brand" style={{ width: `${pct}%` }} />
      </span>
    </div>
  );
}

const NEWS_LABELS: Record<string, string> = {
  acquisition: "Acquisition",
  leadership_change: "Leadership change",
  material_agreement: "Major agreement signed",
  contract_award: "Contract award",
  migration: "Technology migration",
  expansion: "Expansion",
  product_launch: "Product launch",
  funding: "Funding",
};
const NEWS_SOURCES: Record<string, string> = { sec_edgar: "SEC filing", usaspending: "US federal contract" };

const fmt = (n: number | null | undefined) => (n == null ? "—" : String(Math.round(n * 10) / 10));

export default function Opportunities({ user }: { user: User }) {
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const roleFamily = params.get("family") ?? "";
  const company = params.get("company") ?? "";
  const minScore = Number(params.get("min") ?? "0") || 0;
  const includeExcluded = params.get("excluded") === "1";
  const salesStage = params.get("sales") ?? "";
  const relationship = params.get("rel") ?? "";
  // Command Center filters (plan section 9), under "More filters"
  const clientType = params.get("client") ?? "";
  const trigger = params.get("trigger") ?? "";
  const source = params.get("source") ?? "";
  const freshDays = Number(params.get("fresh") ?? "0") || 0;
  const offshore = params.get("offshore") ?? "";
  const minOpenings = Number(params.get("minopen") ?? "0") || 0;
  const owner = params.get("owner") ? Number(params.get("owner")) : undefined;
  const country = params.get("country") ?? "";
  const moreCount = [clientType, trigger, source, freshDays, offshore, minOpenings, owner, country].filter(Boolean).length;
  const [more, setMore] = useState(moreCount > 0);
  const owners = useQuery({ queryKey: ["opportunity-owners"], queryFn: fetchOpportunityOwners, enabled: more, staleTime: 60_000 });
  const cc = useQuery({
    queryKey: ["command-center", { days: 90 }],
    queryFn: () => fetchCommandCenter({ days: 90 }),
    enabled: more,
    staleTime: 5 * 60_000,
  });
  const page = Math.max(1, Number(params.get("page") ?? "1") || 1);
  const [companyInput, setCompanyInput] = useState(company);
  const [open, setOpen] = useState<number | null>(null);

  const update = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    if (!("page" in changes)) next.delete("page"); // a new filter starts on page 1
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
    queryKey: [
      "opportunities",
      { status, roleFamily, company, minScore, includeExcluded, salesStage, relationship, clientType, trigger, source, freshDays, offshore, minOpenings, owner, country, page },
    ],
    queryFn: () =>
      fetchOpportunities({
        status,
        roleFamily,
        company,
        minScore,
        includeExcluded,
        salesStage,
        relationship,
        clientType,
        trigger,
        source,
        freshDays,
        offshore,
        minOpenings,
        owner,
        country,
        page,
        pageSize: PAGE_SIZE,
      }),
    placeholderData: keepPreviousData,
  });
  const s = stats.data;
  const volumeMode = s ? s.snapshot_days < MIN_HISTORY_DAYS : false;
  const openCount = s
    ? ["detected", "corroborated", "prioritized", "buyer_qualification", "nurture"].reduce(
        (n, k) => n + (s.triggers_by_status[k] ?? 0),
        0,
      )
    : 0;

  return (
    <>
      <PageHeader
        title="Opportunities"
        subtitle={
          s?.last_recorded_day
            ? `Companies hiring in our skill areas, from Agent 4 · last recorded ${formatDate(s.last_recorded_day)}`
            : "Companies hiring in our skill areas, from Agent 4"
        }
      />

      {stats.isError ? <ErrorBox error={stats.error} /> : null}
      {s ? (
        <Card>
          <div className="grid grid-cols-[repeat(auto-fit,minmax(140px,1fr))] gap-4">
            <MiniStat label="Open opportunities" value={openCount} />
            <MiniStat label="Prioritized" value={s.triggers_by_status.prioritized ?? 0} />
            <MiniStat label="Unique tech openings" value={s.ledger_openings.toLocaleString()} />
            <MiniStat label="Companies tracked" value={s.companies.toLocaleString()} hint={`${s.companies_on_target_list} on target list`} />
            <MiniStat label="Days of history" value={s.snapshot_days} hint={s.snapshot_first_day ? `since ${formatDate(s.snapshot_first_day)}` : undefined} />
          </div>
        </Card>
      ) : null}

      {sd ? (
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
            <span className="text-xs font-semibold uppercase tracking-wide text-muted">Sales steps so far (all time)</span>
            {user.is_admin ? (
              <a href={outcomesCsvUrl()} className="text-sm font-semibold text-brand">
                Export CSV
              </a>
            ) : null}
          </div>
          <div className="grid grid-cols-[repeat(auto-fit,minmax(96px,1fr))] gap-3">
            {SALES_STAGES.map((st) => (
              <MiniStat key={st.value} label={st.label} value={sd.by_stage[st.value] ?? 0} />
            ))}
          </div>
          {Object.keys(sd.lost_reasons).length ? (
            <p className="m-0 mt-3 text-xs text-muted">
              Lost because:{" "}
              {Object.entries(sd.lost_reasons)
                .sort((a, b) => b[1] - a[1])
                .map(([k, n]) => `${k.replace(/_/g, " ")} ${n}`)
                .join(" · ")}
            </p>
          ) : null}
        </Card>
      ) : null}

      {volumeMode ? (
        <p role="note" className="m-0 p-4 rounded-lg bg-[#FFF8E6] border border-[#FCE3A6] text-[#7A4B00] text-sm">
          <span className="font-semibold">Early days:</span> Agent 4 has {s?.snapshot_days ?? 0} of {MIN_HISTORY_DAYS} days of
          history, so scores show <span className="font-semibold">hiring volume, not acceleration</span>. Spikes against a
          company's usual pace show up after about 4 weeks of daily records.
        </p>
      ) : null}

      <section aria-label="Filters" className="bg-white border border-line rounded-xl p-4 flex flex-wrap items-end gap-4">
        <div className="flex-[2_1_200px] flex flex-col gap-1.5">
          <label htmlFor="oq" className="text-[13px] font-medium text-body">Search company</label>
          <input
            id="oq"
            type="search"
            value={companyInput}
            onChange={(e) => setCompanyInput(e.target.value)}
            placeholder="e.g. Accenture"
            className="min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white"
          />
        </div>
        <div className="flex-[1_1_160px] flex flex-col gap-1.5">
          <label htmlFor="ostatus" className="text-[13px] font-medium text-body">Status</label>
          <select
            id="ostatus"
            value={status}
            onChange={(e) => update({ status: e.target.value })}
            className="min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white"
          >
            {STATUS_FILTERS.map((f) => (
              <option key={f.value} value={f.value}>
                {f.label}
                {s && f.value ? ` (${s.triggers_by_status[f.value] ?? 0})` : ""}
              </option>
            ))}
          </select>
        </div>
        <div className="flex-[1_1_180px] flex flex-col gap-1.5">
          <label htmlFor="ofamily" className="text-[13px] font-medium text-body">Skill area</label>
          <select
            id="ofamily"
            value={roleFamily}
            onChange={(e) => update({ family: e.target.value })}
            className="min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white"
          >
            <option value="">All skill areas</option>
            {Object.entries(FAMILY_LABELS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </div>
        <div className="flex-[1_1_120px] flex flex-col gap-1.5">
          <label htmlFor="omin" className="text-[13px] font-medium text-body">Min score</label>
          <select
            id="omin"
            value={String(minScore)}
            onChange={(e) => update({ min: e.target.value === "0" ? "" : e.target.value })}
            className="min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white"
          >
            {[0, 10, 20, 25, 30].map((n) => (
              <option key={n} value={n}>
                {n ? `${n}+` : "Any"}
              </option>
            ))}
          </select>
        </div>
        <div className="flex-[1_1_150px] flex flex-col gap-1.5">
          <label htmlFor="osales" className="text-[13px] font-medium text-body">Sales stage</label>
          <select
            id="osales"
            value={salesStage}
            onChange={(e) => update({ sales: e.target.value })}
            className="min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white"
          >
            <option value="">Any</option>
            <option value="none">Not contacted yet</option>
            <option value="in_progress">In progress</option>
            <option value="placed">Placed</option>
            <option value="lost">Lost</option>
          </select>
        </div>
        <div className="flex-[0_1_220px] min-w-0 flex flex-col gap-1.5">
          <label htmlFor="orel" className="text-[13px] font-medium text-body">Relationship</label>
          <select
            id="orel"
            value={relationship}
            onChange={(e) => update({ rel: e.target.value })}
            className="min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white"
          >
            <option value="">Any</option>
            <option value="any">We know them</option>
            <option value="past_client">Past clients hiring again</option>
          </select>
        </div>
        <label className="min-h-11 flex items-center gap-2 text-sm font-medium text-body cursor-pointer">
          <input
            type="checkbox"
            checked={includeExcluded}
            onChange={(e) => update({ excluded: e.target.checked ? "1" : "" })}
            className="w-4 h-4"
          />
          Show excluded
        </label>
        <button
          type="button"
          aria-expanded={more}
          onClick={() => setMore(!more)}
          className="min-h-11 px-1 text-sm font-semibold text-brand bg-transparent border-0 cursor-pointer"
        >
          {more ? "Fewer filters" : `More filters${moreCount ? ` (${moreCount})` : ""}`}
        </button>
        {more ? (
          <div className="basis-full flex flex-wrap items-end gap-4 pt-3 border-t border-line-soft">
            <MoreSelect id="oclient" label="Client type" value={clientType} onChange={(v) => update({ client: v })}
              options={[["", "Any"], ["own", "End client / own demand"], ["client_demand", "Staffing firm (client demand)"]]} />
            <MoreSelect id="otrigger" label="Trigger" value={trigger} onChange={(v) => update({ trigger: v })}
              options={[["", "Any"], ["hiring_velocity", "Hiring speeding up"], ["demand_recurrence", "Past client hiring again"]]} />
            <MoreSelect id="ooff" label="India eligibility" value={offshore} onChange={(v) => update({ offshore: v })}
              options={[["", "Any"], ["fits", "Has Eligible or Likely openings"], ["eligible", "Has Eligible openings"]]} />
            <MoreSelect id="ofresh" label="Newest opening" value={freshDays ? String(freshDays) : ""} onChange={(v) => update({ fresh: v })}
              options={[["", "Any age"], ["2", "Last 2 days"], ["7", "Last 7 days"], ["14", "Last 14 days"]]} />
            <MoreSelect id="ominopen" label="New openings (14 days)" value={minOpenings ? String(minOpenings) : ""} onChange={(v) => update({ minopen: v })}
              options={[["", "Any"], ["3", "3 or more"], ["5", "5 or more"], ["10", "10 or more"]]} />
            <MoreSelect id="osource" label="Source" value={source} onChange={(v) => update({ source: v })}
              options={[["", "Any"], ...(cc.data?.facets.sources ?? (source ? [source] : [])).map((x): [string, string] => [x, x])]} />
            <MoreSelect id="ocountry" label="Hires in country" value={country} onChange={(v) => update({ country: v })}
              options={[["", "Any"], ...(cc.data?.facets.countries ?? (country ? [country] : [])).map((x): [string, string] => [x, x])]} />
            <MoreSelect id="oowner" label="Account owner" value={owner != null ? String(owner) : ""} onChange={(v) => update({ owner: v })}
              options={[["", "Anyone"], ...(owners.data ?? []).map((u): [string, string] => [String(u.id), `${u.name} (${u.opportunities})`])]} />
          </div>
        ) : null}
      </section>

      {list.isError ? <ErrorBox error={list.error} /> : null}
      {list.isLoading ? <Loading /> : null}
      {list.data && list.data.items.length === 0 ? (
        <p className="m-0 text-sm text-muted">No opportunities match these filters.</p>
      ) : null}

      {list.data && list.data.items.length > 0 ? (
        <Card className="p-0 overflow-hidden">
          <p className="m-0 px-5 pt-4 text-xs text-muted">
            {list.data.total.toLocaleString()} opportunities · best score first · click a row for the evidence
          </p>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1000px] border-collapse text-sm">
              <thead>
                <tr className="text-left text-muted text-xs uppercase tracking-wide">
                  <th scope="col" className="px-5 py-2.5 font-semibold">Company</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Skill area</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Score</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold text-right">New openings (14d)</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Status</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Sales</th>
                  <th scope="col" className="pl-3 pr-5 py-2.5 font-semibold">Why</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((o) => (
                  <Fragment key={o.id}>
                    <tr
                      className={`border-t border-line-soft align-top cursor-pointer hover:bg-canvas ${open === o.id ? "bg-[#FAFBFF]" : ""}`}
                      onClick={() => setOpen(open === o.id ? null : o.id)}
                    >
                      <td className="px-5 py-3">
                        <button
                          type="button"
                          aria-expanded={open === o.id}
                          className="font-semibold text-left text-ink bg-transparent border-0 p-0 cursor-pointer"
                        >
                          {o.company ?? o.company_key} {open === o.id ? "▴" : "▾"}
                        </button>
                        <div className="flex flex-wrap gap-1 mt-1">
                          {o.past_client ? <Chip tone="brand">Past client</Chip> : null}
                          {o.corroborated ? <Chip tone="brand">Hiring + news</Chip> : null}
                          {!o.past_client && o.relationship?.level && o.relationship.level !== "contact" ? (
                            <Chip>{RELATIONSHIP_LABELS[o.relationship.level]}</Chip>
                          ) : null}
                          {o.demand_kind === "client_demand" ? <Chip>Staffing · client demand</Chip> : null}
                          {o.target_id ? <Chip tone="brand">Target list</Chip> : null}
                          {o.excluded_reason ? <Chip>Excluded</Chip> : null}
                        </div>
                      </td>
                      <td className="px-3 py-3 whitespace-nowrap">{familyLabel(o.role_family)}</td>
                      <td className="px-3 py-3"><ScoreCell o={o} /></td>
                      <td className="px-3 py-3 text-right tabular-nums">
                        <div className="font-semibold">{o.recent_openings ?? "—"}</div>
                        {o.signal_kind === "acceleration" && o.velocity != null ? (
                          <div className="text-xs text-muted">x{o.velocity.toFixed(1)} usual pace</div>
                        ) : (
                          <div className="text-xs text-muted">volume</div>
                        )}
                      </td>
                      <td className="px-3 py-3"><StatusBadge status={o.status} /></td>
                      <td className="px-3 py-3 text-xs whitespace-nowrap">
                        {o.outcome_stage ? (
                          <>
                            <div className="font-semibold text-body">{SALES_LABELS[o.outcome_stage]}</div>
                            <div className="text-muted">{formatDate(o.outcome_at)}</div>
                          </>
                        ) : (
                          <span className="text-muted">—</span>
                        )}
                      </td>
                      <td className="pl-3 pr-5 py-3 text-xs text-body max-w-[340px]">
                        {o.excluded_reason ? <div className="text-[#B42318] mb-1">{o.excluded_reason}</div> : null}
                        {o.why ?? "—"}
                      </td>
                    </tr>
                    {open === o.id ? (
                      <tr className="bg-[#FAFBFF]">
                        <td colSpan={7} className="px-5 py-4">
                          <OpportunityPanel id={o.id} user={user} />
                        </td>
                      </tr>
                    ) : null}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
          {list.data.pages > 1 ? (
            <nav aria-label="Pages" className="flex items-center justify-between px-5 py-3 border-t border-line-soft text-sm">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => update({ page: String(page - 1) })}
                className="min-h-10 px-3.5 rounded-lg border border-[#D0D5DD] bg-white font-semibold disabled:opacity-40"
              >
                Previous
              </button>
              <span className="text-muted">
                Page {page} of {list.data.pages}
              </span>
              <button
                type="button"
                disabled={page >= list.data.pages}
                onClick={() => update({ page: String(page + 1) })}
                className="min-h-10 px-3.5 rounded-lg border border-[#D0D5DD] bg-white font-semibold disabled:opacity-40"
              >
                Next
              </button>
            </nav>
          ) : null}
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

  if (detail.isLoading) return <Loading />;
  if (detail.isError) return <ErrorBox error={detail.error} />;
  if (!d) return null;
  const stepJobs = (evidence.data?.openings ?? [])
    .filter((op) => op.jobs[0])
    .map((op) => ({ id: op.jobs[0].id, title: op.title ?? op.jobs[0].title }));

  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <div className="flex flex-col gap-4 min-w-0">
        <div className="flex flex-col gap-1">
          <span className="text-xs font-semibold uppercase tracking-wide text-muted">Suggested next step</span>
          <p className="m-0 text-sm text-ink">{d.next_action ?? "—"}</p>
        </div>
        {d.signal_note ? <p className="m-0 text-xs text-[#7A4B00]">{d.signal_note}</p> : null}

        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-semibold uppercase tracking-wide text-muted">New openings per day (60 days)</span>
          {trend.data ? <TrendBars series={trend.data.series} /> : trend.isError ? <ErrorBox error={trend.error} /> : <Loading />}
        </div>

        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-semibold uppercase tracking-wide text-muted">
            Openings behind it{evidence.data ? ` (since ${formatDate(evidence.data.since)})` : ""}
          </span>
          {evidence.isLoading ? <Loading /> : null}
          {evidence.isError ? <ErrorBox error={evidence.error} /> : null}
          {evidence.data && evidence.data.openings.length === 0 ? (
            <p className="m-0 text-sm text-muted">No openings in the last 14 days.</p>
          ) : null}
          {evidence.data && evidence.data.openings.length > 0 ? (
            <ul className="m-0 p-0 list-none flex flex-col divide-y divide-line-soft border border-line rounded-lg bg-white max-h-[320px] overflow-auto">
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
                        {op.title ?? "Original posting"} ↗
                      </a>
                    ) : (
                      <span className="text-sm text-body">{op.title ?? "Job no longer listed"}</span>
                    )}
                    {op.jobs[0] && (op.url ?? op.jobs[0].url) ? (
                      <a href={(op.url ?? op.jobs[0].url) as string} target="_blank" rel="noreferrer" className="text-xs text-muted">
                        original ↗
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

        <SalesSteps id={d.id} jobs={stepJobs} />

        <RequirementsBox id={d.id} roleFamily={d.role_family} jobs={stepJobs} user={user} />

        <dl className="m-0 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 text-sm">
          <dt className="text-muted">Score</dt>
          <dd className="m-0">
            {fmt(d.score)} / {d.score_max_now} (hiring {fmt(d.h)}, project news {fmt(d.p)}, relationship {fmt(d.r)}, offshore fit {fmt(d.f)}
            {d.f_provisional ? " provisional" : ""}, source {fmt(d.c)})
          </dd>
          <dt className="text-muted">Relationship</dt>
          <dd className="m-0">
            {d.relationship?.level ? (
              <>
                {RELATIONSHIP_LABELS[d.relationship.level]}
                {d.relationship.basis_on ? ` (${formatDate(d.relationship.basis_on)})` : ""}
                {d.relationship.said_no_on ? (
                  <span className="text-[#B42318]"> · said no to offshore on {formatDate(d.relationship.said_no_on)}</span>
                ) : null}
              </>
            ) : (
              <span className="text-muted">none in our records yet</span>
            )}
          </dd>
          <dt className="text-muted">Company type</dt>
          <dd className="m-0">{d.company_type ?? "—"}</dd>
          <dt className="text-muted">First detected</dt>
          <dd className="m-0">{formatDate(d.first_detected_at)}</dd>
          <dt className="text-muted">History since</dt>
          <dd className="m-0">{formatDate(d.history_start)}</dd>
        </dl>

        {d.signals.some((s) => s.source && s.source in NEWS_SOURCES) ? (
          <div className="flex flex-col gap-1.5">
            <span className="text-xs font-semibold uppercase tracking-wide text-muted">Company news</span>
            <ul className="m-0 pl-4 text-sm flex flex-col gap-1">
              {d.signals
                .filter((s) => s.source && s.source in NEWS_SOURCES)
                .map((s, i) => {
                  const heads = (s.metrics?.headlines as string[] | undefined) ?? [];
                  const urls = (s.evidence?.urls ?? []).slice(0, 3);
                  return (
                    <li key={i}>
                      {formatDate(s.observed_on)}: {NEWS_LABELS[s.type] ?? s.type.replace(/_/g, " ")}
                      <span className="text-muted"> ({NEWS_SOURCES[s.source ?? ""]})</span>
                      {heads[0] ? <span>: “{heads[0]}”</span> : null}
                      {urls.map((u, j) => (
                        <a key={u} href={u} target="_blank" rel="noreferrer" className="text-brand ml-1.5 text-xs">
                          {s.source === "usaspending" ? "award" : "filing"}
                          {urls.length > 1 ? ` ${j + 1}` : ""} ↗
                        </a>
                      ))}
                    </li>
                  );
                })}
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

/** Requirements a buyer gave for this opportunity, and the form to add one (an admin confirms it later). */
function RequirementsBox({
  id,
  roleFamily,
  jobs,
  user,
}: {
  id: number;
  roleFamily: string;
  jobs: { id: number; title: string | null }[];
  user: User;
}) {
  const [adding, setAdding] = useState(false);
  const [saved, setSaved] = useState(false);
  const reqs = useQuery({
    queryKey: ["requirements", { triggerId: id }],
    queryFn: () => fetchRequirements({ triggerId: id, page: 1, pageSize: 50 }),
  });
  return (
    <div className="flex flex-col gap-2 p-3 rounded-lg border border-line bg-white">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-muted">Buyer requirements</span>
        {!adding ? (
          <button
            type="button"
            onClick={() => {
              setAdding(true);
              setSaved(false);
            }}
            className="min-h-9 px-3 rounded-lg text-sm font-semibold bg-white border border-[#D0D5DD]"
          >
            Add requirement
          </button>
        ) : null}
      </div>
      {reqs.isError ? <ErrorBox error={reqs.error} /> : null}
      {reqs.data && reqs.data.items.length === 0 && !adding ? (
        <p className="m-0 text-xs text-muted">None yet. Add one when the buyer tells you what they need.</p>
      ) : null}
      {reqs.data && reqs.data.items.length > 0 ? (
        <ul className="m-0 p-0 list-none flex flex-col gap-1.5 text-sm">
          {reqs.data.items.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-2">
              <Link to={`/requirements?status=all&open=${r.id}`} className="text-brand font-semibold">
                {r.title}
              </Link>
              <span className="text-xs text-muted">{r.positions == null ? "positions not given" : `${r.positions} positions`}</span>
              <RequirementStatusBadge status={r.status} />
            </li>
          ))}
        </ul>
      ) : null}
      {saved ? (
        <p role="status" className="m-0 text-xs text-[#11692F]">
          {user.is_admin ? "Saved. Open it above to check the facts and confirm it." : "Saved. It is waiting for an admin to review it."}
        </p>
      ) : null}
      {adding ? (
        <div className="pt-2 border-t border-line-soft">
          <RequirementForm
            triggerId={id}
            defaultRoleFamily={roleFamily}
            jobs={jobs}
            onDone={() => {
              setAdding(false);
              setSaved(true);
            }}
            onCancel={() => setAdding(false)}
          />
        </div>
      ) : null}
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
    <div className="flex flex-col gap-2 p-3 rounded-lg border border-line bg-white">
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
            className="min-h-10 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white"
          />
          <div className="flex flex-wrap gap-2">
            {steps.map((to) => (
              <button
                key={to}
                type="button"
                disabled={m.isPending}
                onClick={() => m.mutate(to)}
                className={`min-h-10 px-3.5 rounded-lg text-sm font-semibold border disabled:opacity-50 ${
                  to === "rejected"
                    ? "bg-white text-[#B42318] border-[#FECDCA] hover:bg-[#FEF3F2]"
                    : "bg-brand text-white border-brand"
                }`}
              >
                {ACTION_LABELS[to]}
              </button>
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
        <p role="alert" className="m-0 text-xs text-[#B42318]">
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
        className="h-14 bg-white border border-line rounded-md"
      >
        {series.map((p, i) => {
          const bh = p.new_openings ? Math.max(2, (p.new_openings / max) * (h - 4)) : 0;
          return (
            <rect key={p.day} x={i * (w + gap)} y={h - bh} width={w} height={bh} className="fill-brand">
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
