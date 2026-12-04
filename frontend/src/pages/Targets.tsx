import { Fragment, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { fetchTargetContacts, fetchTargetSummary, fetchTargets, type Target } from "../api";
import { ContactList } from "../components/ContactVendor";
import {
  Button, Card, EmptyState, ErrorState, Icon, inputCls, labelCls, LoadingRows, PageHeader, Pagination, Segmented, selectCls, StatCard, tdCls, thCls,
} from "../components/kit";
import { SourceBadge } from "../components/ui";
import { formatDate, formatDateTime } from "../lib/format";
import { priorityPill } from "../lib/labels";
import CompanyMark from "../components/CompanyMark";

const PRIORITIES = ["", "P1", "P2", "P3"];
const MATCHES = [
  { value: "", label: "All" },
  { value: "matched", label: "Board found" },
  { value: "possible", label: "Needs check" },
  { value: "none", label: "No board" },
];

const MATCH_LABEL: Record<Target["ats_match"], string> = {
  confirmed: "Confirmed",
  likely: "Likely",
  possible: "Check",
  none: "",
};

const TYPE_LABELS: Record<string, string> = { end_client: "End client", staffing_vendor: "Staffing vendor", system_integrator: "System integrator", msp: "MSP" };
const typeLabel = (t: string | null) => (t ? TYPE_LABELS[t] ?? t.replace(/_/g, " ") : "—");
const PAGE = 7;
type Sort = "jobs_7d" | "jobs_total" | "jobs_2d" | "name" | "contacts" | "priority";
const SORTS: { value: Sort; label: string }[] = [
  { value: "jobs_7d", label: "Most jobs, last 7 days" }, { value: "jobs_2d", label: "Most jobs, last 2 days" },
  { value: "jobs_total", label: "Most open jobs" }, { value: "contacts", label: "Most contacts" },
  { value: "priority", label: "Priority (P1 first)" }, { value: "name", label: "Name (A–Z)" },
];

function PriorityPill({ priority }: { priority: string | null }) {
  if (!priority) return <span className="text-muted">—</span>;
  return <span className={`inline-flex items-center px-2.5 py-0.5 rounded-md border text-xs font-semibold whitespace-nowrap ${priorityPill(priority)}`}>{priority}</span>;
}

function AtsCell({ t }: { t: Target }) {
  if (t.ats_match === "none" || !t.ats_provider)
    return (
      <div className="flex flex-col gap-0.5">
        <span className="text-muted text-xs">No board found</span>
        {t.career_ats ? (
          <span className="text-xs text-body" title={t.career_page ?? undefined}>
            Careers site uses: <span className="font-semibold">{t.career_ats}</span>
          </span>
        ) : null}
      </div>
    );
  return (
    <div className="flex flex-col gap-1 items-start">
      <div className="flex items-center gap-1.5">
        <SourceBadge source={t.ats_provider} />
        <span
          title={t.ats_note ?? undefined}
          className={`text-xs font-semibold ${t.ats_match === "possible" ? "text-orange" : "text-muted"}`}
        >
          {MATCH_LABEL[t.ats_match]}
        </span>
      </div>
      <span className="text-xs text-muted">{t.ats_slug}</span>
    </div>
  );
}

export default function Targets() {
  const [params, setParams] = useSearchParams();
  const [openContacts, setOpenContacts] = useState<number | null>(null);
  const q = params.get("q") ?? "";
  const companyType = params.get("type") ?? "";
  const priority = params.get("priority") ?? "";
  const match = params.get("match") ?? "";
  const hiring = params.get("hiring") === "1";
  const [qInput, setQInput] = useState(q);

  const update = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    setParams(next, { replace: true });
  };

  useEffect(() => {
    const t = setTimeout(() => {
      if (qInput !== q) update({ q: qInput.trim(), page: "" });
    }, 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qInput]);

  const sort = (params.get("sort") ?? "jobs_7d") as Sort;
  const page = Math.max(1, Number(params.get("page") ?? "1") || 1);
  const summary = useQuery({ queryKey: ["target-summary"], queryFn: fetchTargetSummary });
  const targets = useQuery({
    queryKey: ["targets", { q, companyType, priority, match, hiring }],
    queryFn: () => fetchTargets({ q, companyType, priority, match, hiring }),
    placeholderData: keepPreviousData,
  });
  const s = summary.data;
  const boardsFound = s ? s.total - (s.by_match.none ?? 0) : 0;
  const sorted = useMemo(() => {
    const rows = [...(targets.data ?? [])];
    const cmp: Record<Sort, (a: Target, b: Target) => number> = {
      jobs_7d: (a, b) => b.jobs_7d - a.jobs_7d || b.jobs_total - a.jobs_total,
      jobs_2d: (a, b) => b.jobs_2d - a.jobs_2d || b.jobs_7d - a.jobs_7d,
      jobs_total: (a, b) => b.jobs_total - a.jobs_total,
      contacts: (a, b) => (b.contacts ?? 0) - (a.contacts ?? 0),
      priority: (a, b) => (a.priority ?? "P9").localeCompare(b.priority ?? "P9") || b.jobs_7d - a.jobs_7d,
      name: (a, b) => a.name.localeCompare(b.name),
    };
    return rows.sort(cmp[sort] ?? cmp.jobs_7d);
  }, [targets.data, sort]);
  const pages = Math.max(1, Math.ceil(sorted.length / PAGE));
  const rows = sorted.slice((page - 1) * PAGE, page * PAGE);
  const filterOn = Boolean(q || companyType || priority || match || hiring);

  return (
    <>
      <PageHeader
        title="Companies"
        subtitle={s?.matched_at ? `Ziventra target companies, matched to ATS boards and live jobs · updated ${formatDateTime(s.matched_at)}` : "Ziventra target companies, matched to ATS boards and live jobs"}
      />

      {summary.isError ? <ErrorState error={summary.error} onRetry={() => summary.refetch()} /> : null}
      <section aria-label="Company numbers" className="grid grid-cols-2 lg:grid-cols-5 gap-4">
        <StatCard tone="dark" icon="building" label="Target companies" loading={summary.isLoading} value={s?.total.toLocaleString() ?? "—"} hint={s ? Object.entries(s.by_type).map(([k, v]) => `${v} ${typeLabel(k).toLowerCase()}`).slice(0, 2).join(" · ") : undefined} />
        <StatCard icon="activity" label="Hiring, last 7 days" loading={summary.isLoading} value={s?.hiring_7d.toLocaleString() ?? "—"} hint={s ? `${Math.round((s.hiring_7d / Math.max(1, s.total)) * 100)}% of targets` : undefined} />
        <StatCard icon="briefcase" label="Jobs, last 7 days" loading={summary.isLoading} value={s?.jobs_7d.toLocaleString() ?? "—"} hint="posted by target companies" />
        <StatCard icon="check" label="ATS board found" loading={summary.isLoading} value={s ? boardsFound.toLocaleString() : "—"} hint={s ? `${s.by_match.confirmed ?? 0} confirmed` : undefined} />
        <StatCard icon="alert" label="Board needs check" loading={summary.isLoading} value={s?.by_match.possible?.toLocaleString() ?? "—"} hint="uncertain ATS match" />
      </section>

      <Card className="flex flex-wrap items-end gap-4" as="section" aria-label="Filters">
        <div className="flex-[2_1_220px] flex flex-col gap-1.5">
          <label htmlFor="tq" className={labelCls}>Search company</label>
          <input id="tq" type="search" value={qInput} onChange={(e) => setQInput(e.target.value)} placeholder="e.g. Databricks, Collabera" className={inputCls} />
        </div>
        <div className="flex-[1_1_170px] flex flex-col gap-1.5">
          <label htmlFor="ttype" className={labelCls}>Company type</label>
          <select id="ttype" value={companyType} onChange={(e) => update({ type: e.target.value, page: "" })} className={selectCls}>
            <option value="">All types</option>
            {Object.keys(s?.by_type ?? {}).sort().map((t) => <option key={t} value={t}>{typeLabel(t)} ({s?.by_type[t]})</option>)}
          </select>
        </div>
        <fieldset className="flex flex-col gap-1.5 border-0 p-0 m-0">
          <legend className={`${labelCls} mb-1.5`}>Priority</legend>
          <Segmented label="Priority" value={priority} onChange={(v) => update({ priority: v, page: "" })} options={PRIORITIES.map((p) => ({ value: p, label: p || "All" }))} />
        </fieldset>
        <div className="flex-[1_1_150px] flex flex-col gap-1.5">
          <label htmlFor="tmatch" className={labelCls}>ATS board</label>
          <select id="tmatch" value={match} onChange={(e) => update({ match: e.target.value, page: "" })} className={selectCls}>
            {MATCHES.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
          </select>
        </div>
        <div className="flex-[1_1_190px] flex flex-col gap-1.5">
          <label htmlFor="tsort" className={labelCls}>Sort by</label>
          <select id="tsort" value={sort} onChange={(e) => update({ sort: e.target.value === "jobs_7d" ? "" : e.target.value, page: "" })} className={selectCls}>
            {SORTS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </div>
        <label className="min-h-11 flex items-center gap-2.5 text-sm font-semibold text-body cursor-pointer">
          <input type="checkbox" checked={hiring} onChange={(e) => update({ hiring: e.target.checked ? "1" : "", page: "" })} className="w-[18px] h-[18px] accent-[var(--color-brand)]" />
          Hiring in last 7 days
        </label>
      </Card>

      {targets.isError ? <ErrorState error={targets.error} onRetry={() => targets.refetch()} /> : null}
      {targets.isLoading ? <Card><LoadingRows rows={8} /></Card> : null}
      {targets.data && targets.data.length === 0 ? (
        <Card padded={false}><EmptyState icon="building" title="No companies match these filters" action={filterOn ? <Button onClick={() => { setQInput(""); update({ q: "", type: "", priority: "", match: "", hiring: "", page: "" }); }}>Clear filters</Button> : undefined} /></Card>
      ) : null}

      {rows.length > 0 ? (
        <Card padded={false} className="overflow-hidden">
          <div className="relative overflow-x-auto">
            <table className="w-full min-w-[1040px] border-collapse text-sm">
              <thead>
                <tr>
                  <th scope="col" className={thCls}>Company</th>
                  <th scope="col" className={thCls}>Priority</th>
                  <th scope="col" className={thCls}>ATS</th>
                  <th scope="col" className={`${thCls} text-right`}>2 days</th>
                  <th scope="col" className={`${thCls} text-right`}>7 days</th>
                  <th scope="col" className={`${thCls} text-right`}>All jobs</th>
                  <th scope="col" className={thCls}>Contacts</th>
                  <th scope="col" className={thCls}>Top roles</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((t) => (
                  <Fragment key={t.id}>
                    <tr className="align-top hover:bg-hover">
                      <td className={tdCls}>
                        <div className="flex items-center gap-3">
                          <CompanyMark name={t.name} website={t.website} targetId={t.id} size={36} />
                          <div className="min-w-0">
                            <Link to={`/companies/${t.id}`} className="font-bold text-ink no-underline hover:text-brand">{t.name}</Link>
                            <div className="text-xs text-muted">
                              {typeLabel(t.company_type)}{t.industry ? ` · ${t.industry}` : ""}
                              {t.website ? <> · <a href={t.website} target="_blank" rel="noreferrer" className="text-brand underline underline-offset-2">website</a></> : null}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className={tdCls}><PriorityPill priority={t.priority} /></td>
                      <td className={tdCls}><AtsCell t={t} /></td>
                      <td className={`${tdCls} text-right tnum`}>{t.jobs_2d || "—"}</td>
                      <td className={`${tdCls} text-right tnum font-bold`}>{t.jobs_7d || "—"}</td>
                      <td className={`${tdCls} text-right tnum`}>
                        {t.jobs_total ? <Link to={`/jobs?q=${encodeURIComponent(t.board_company || t.name)}`} className="text-brand font-semibold">{t.jobs_total}</Link> : "—"}
                      </td>
                      <td className={tdCls}>
                        {t.contacts ? (
                          <button type="button" aria-expanded={openContacts === t.id} onClick={() => setOpenContacts(openContacts === t.id ? null : t.id)}
                            className="inline-flex items-center gap-1 min-h-8 text-brand font-semibold text-sm whitespace-nowrap bg-transparent border-0 cursor-pointer">
                            {t.contacts} contact{t.contacts > 1 ? "s" : ""}<Icon name="chevronDown" size={14} className={openContacts === t.id ? "rotate-180" : ""} />
                          </button>
                        ) : <span className="text-muted">—</span>}
                      </td>
                      <td className={`${tdCls} text-xs text-body max-w-[300px]`}>
                        {t.top_titles ?? <span className="text-muted">—</span>}
                        {t.last_posted_at ? <div className="text-muted mt-1">Latest {formatDate(t.last_posted_at)}</div> : null}
                      </td>
                    </tr>
                    {openContacts === t.id ? (
                      <tr className="bg-canvas"><td colSpan={8} className="px-5 py-3"><TargetContacts id={t.id} /></td></tr>
                    ) : null}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
          <div className="px-5 py-4 border-t border-line">
            <Pagination page={Math.min(page, pages)} pages={pages} onPage={(p) => { update({ page: p > 1 ? String(p) : "" }); window.scrollTo({ top: 0 }); }}
              summary={`${sorted.length.toLocaleString()} companies · "Check" means the board match is uncertain`} />
          </div>
        </Card>
      ) : null}
    </>
  );
}

/** Everyone in the contact sheet for one target, best first (work email, then personal, then LinkedIn). */
function TargetContacts({ id }: { id: number }) {
  const q = useQuery({ queryKey: ["target-contacts", id], queryFn: () => fetchTargetContacts(id), staleTime: 5 * 60_000 });
  if (q.isLoading) return <LoadingRows rows={3} />;
  if (q.error) return <ErrorState error={q.error} compact />;
  if (!q.data || q.data.length === 0) return <p className="m-0 text-sm text-muted">No contacts.</p>;
  return (
    <div className="max-h-[420px] overflow-auto">
      <ContactList contacts={q.data} />
    </div>
  );
}
