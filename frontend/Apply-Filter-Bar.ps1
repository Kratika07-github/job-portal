<#
  Apply-Filter-Bar.ps1   (run inside D:\job portal\job-portal\frontend)

  Job Explorer: left checkbox sidebar -> horizontal filter bar above the results.
   - row 1: India eligibility as toggle pills with counts
   - row 2: compact dropdowns (Posted, Job type, Work model, Role, Seniority,
            Engagement, Location, Signals, Source) + Clear all
  Same URL filters as before, so links like /jobs?elig=Eligible keep working.
  Backup: .theme-backup-filters-<time>\   Undo: -Restore
#>
[CmdletBinding()]
param([switch]$Restore)

$ErrorActionPreference = 'Stop'
$root = (Get-Location).Path
$utf8 = New-Object System.Text.UTF8Encoding($false)
$files = @('src\components\jobs\JobFilters.tsx', 'src\pages\Jobs.tsx')

if (-not (Test-Path (Join-Path $root $files[1])) -or -not (Test-Path (Join-Path $root 'package.json'))) {
  Write-Host "Ye script frontend folder ke andar chalao:  cd 'D:\job portal\job-portal\frontend'" -ForegroundColor Red
  exit 1
}

if ($Restore) {
  $last = Get-ChildItem -Path $root -Directory -Filter '.theme-backup-filters-*' -Force | Sort-Object Name -Descending | Select-Object -First 1
  if (-not $last) { Write-Host "Koi filter backup nahi mila." -ForegroundColor Red; exit 1 }
  foreach ($rel in $files) { Copy-Item -LiteralPath (Join-Path $last.FullName $rel) -Destination (Join-Path $root $rel) -Force }
  Write-Host "Purane filters wapas aa gaye ($($last.Name))." -ForegroundColor Green
  exit 0
}

$backup = Join-Path $root (".theme-backup-filters-" + (Get-Date -Format 'yyyyMMdd-HHmmss'))
foreach ($rel in $files) {
  $dst = Join-Path $backup $rel
  New-Item -ItemType Directory -Force -Path (Split-Path $dst) | Out-Null
  Copy-Item -LiteralPath (Join-Path $root $rel) -Destination $dst -Force
}

$filters = @'
import { useEffect, useRef, useState, type ReactNode } from "react";

import type { IntelFacets, NameCount } from "../../api";
import { ENGAGEMENT_LABELS, JOB_TYPE_LABELS, label, ROLE_FAMILY_LABELS, SENIORITY_LABELS, WORKPLACE_LABELS } from "../../lib/format";
import { ELIGIBILITY_COLOR, ELIGIBILITY_ORDER } from "../../lib/labels";
import { Icon, inputCls } from "../kit";
import { SOURCE_NAMES } from "../ui";

/** The values every Job Explorer filter reads from the URL (names unchanged from the old page). */
export type JobFilterState = {
  location: string; country: string; hasSalary: boolean; posted: string; types: string[]; remote: boolean;
  applyEmail: boolean; vendor: boolean; tech: boolean; role: string; wm: string; eng: string; level: string;
  unique: boolean; elig: string[]; source: string;
};

export const POSTED = [
  { value: "", label: "Any time" },
  { value: "1", label: "Today" },
  { value: "2", label: "Last 2 days" },
  { value: "7", label: "Last 7 days" },
];
export const JOB_TYPES = ["full_time", "contract", "contract_to_hire", "part_time", "internship", "none"];

const fmt = (n: number | undefined) => (n == null ? "" : n.toLocaleString("en-IN"));

/* ---------- one dropdown button in the bar ---------- */

function Drop({ text, value, active, children, wide = false }: {
  text: string; value?: string; active: boolean; children: (close: () => void) => ReactNode; wide?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        aria-haspopup="true"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className={`inline-flex items-center gap-1.5 h-10 pl-4 pr-3 rounded-full border text-[13px] font-semibold cursor-pointer whitespace-nowrap transition-colors ${
          active ? "bg-forest text-white border-forest" : "bg-white text-body border-line-strong hover:border-ink"
        }`}
      >
        {text}
        {value ? <span className={active ? "text-lime" : "text-muted"}>{value}</span> : null}
        <Icon name="chevronDown" size={15} />
      </button>
      {open ? (
        <div className={`absolute left-0 top-[calc(100%+6px)] z-40 ${wide ? "w-80" : "w-64"} max-h-80 overflow-y-auto p-1.5 rounded-2xl bg-white border border-line shadow-[var(--shadow-pop)] flex flex-col`}>
          {children(() => setOpen(false))}
        </div>
      ) : null}
    </div>
  );
}

function Opt({ on, onClick, children, count }: { on: boolean; onClick: () => void; children: ReactNode; count?: number }) {
  return (
    <button
      type="button"
      role="menuitemcheckbox"
      aria-checked={on}
      onClick={onClick}
      className={`flex items-center gap-2.5 w-full min-h-10 px-3 rounded-xl border-0 text-left text-sm cursor-pointer ${on ? "bg-brand-soft text-brand-dark font-semibold" : "bg-transparent text-body hover:bg-hover"}`}
    >
      <span className="w-4 shrink-0 flex justify-center">{on ? <Icon name="check" size={15} /> : null}</span>
      <span className="flex-1 min-w-0 truncate">{children}</span>
      {count != null ? <span className="text-xs text-muted tnum">{fmt(count)}</span> : null}
    </button>
  );
}

function single(options: NameCount[] | undefined, labels: Record<string, string>, current: string, all: string, pick: (v: string) => void) {
  return (close: () => void) => (
    <>
      <Opt on={!current} onClick={() => { pick(""); close(); }}>{all}</Opt>
      {(options ?? []).map((o) => (
        <Opt key={o.name} on={current === o.name} count={o.count} onClick={() => { pick(o.name); close(); }}>{label(labels, o.name)}</Opt>
      ))}
    </>
  );
}

/** Horizontal filter bar for the Job Explorer: eligibility pills on top, compact dropdowns below. */
export default function JobFilters({ f, update, facets, countries, typeCount, locInput, setLocInput, activeCount }: {
  f: JobFilterState;
  update: (changes: Record<string, string>) => void;
  facets: IntelFacets | undefined;
  countries: NameCount[] | undefined;
  typeCount: (t: string) => number | undefined;
  locInput: string;
  setLocInput: (v: string) => void;
  activeCount: number;
}) {
  const eligCounts = new Map((facets?.eligibility ?? []).map((e) => [e.name, e.count]));
  const toggleElig = (name: string) => update({ elig: (f.elig.includes(name) ? f.elig.filter((x) => x !== name) : [...f.elig, name]).join(",") });
  const toggleType = (t: string) => update({ type: (f.types.includes(t) ? f.types.filter((x) => x !== t) : [...f.types, t]).join(",") });
  const clearAll = () => update({
    elig: "", posted: "", type: "", remote: "", email: "", vendor: "", tech: "", role: "", wm: "", eng: "", level: "", unique: "",
    country: "", source: "", salary: "", location: "",
  });
  const signals = [f.applyEmail, f.vendor, f.hasSalary, f.unique, f.tech].filter(Boolean).length;
  const countryName = (c: string) => (c === "unknown" ? "Not known" : c === "Multiple" ? "Several countries" : c);

  return (
    <section id="job-filters" aria-label="Filters" className="bg-white border border-line rounded-[20px] p-3 sm:p-4 flex flex-col gap-3">
      {facets?.eligibility?.length ? (
        <div className="flex items-center gap-2 overflow-x-auto pb-0.5" role="group" aria-label="India eligibility">
          <span className="shrink-0 pr-1 text-xs font-bold uppercase tracking-[0.06em] text-muted">India</span>
          {ELIGIBILITY_ORDER.filter((e) => eligCounts.has(e)).map((e) => {
            const on = f.elig.includes(e);
            return (
              <button
                key={e}
                type="button"
                aria-pressed={on}
                onClick={() => toggleElig(e)}
                className={`shrink-0 inline-flex items-center gap-2 h-10 px-4 rounded-full border text-[13px] font-semibold cursor-pointer whitespace-nowrap transition-colors ${
                  on ? "bg-forest text-white border-forest" : "bg-canvas text-body border-transparent hover:border-line-strong"
                }`}
              >
                <span aria-hidden="true" className="w-2.5 h-2.5 rounded-full" style={{ background: ELIGIBILITY_COLOR[e] }} />
                {e}
                <span className={`tnum font-medium ${on ? "text-[#CFC7BD]" : "text-muted"}`}>{fmt(eligCounts.get(e))}</span>
              </button>
            );
          })}
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-2">
        <Drop text="Posted" value={f.posted ? POSTED.find((p) => p.value === f.posted)?.label : undefined} active={!!f.posted}>
          {(close) => POSTED.map((p) => <Opt key={p.value} on={f.posted === p.value} onClick={() => { update({ posted: p.value }); close(); }}>{p.label}</Opt>)}
        </Drop>

        <Drop text="Job type" value={f.types.length ? String(f.types.length) : undefined} active={f.types.length > 0}>
          {() => JOB_TYPES.map((t) => <Opt key={t} on={f.types.includes(t)} count={typeCount(t)} onClick={() => toggleType(t)}>{JOB_TYPE_LABELS[t]}</Opt>)}
        </Drop>

        <Drop text="Work model" value={f.wm ? label(WORKPLACE_LABELS, f.wm) : f.remote ? "Remote" : undefined} active={!!f.wm || f.remote}>
          {(close) => (
            <>
              <Opt on={f.remote} count={typeCount("remote")} onClick={() => update({ remote: f.remote ? "" : "1" })}>Listing marked remote</Opt>
              {facets ? (
                <>
                  <span className="px-3 pt-2 pb-1 text-[11px] font-bold uppercase tracking-[0.06em] text-muted">From the post (AI)</span>
                  {single(facets.work_model, WORKPLACE_LABELS, f.wm, "Any", (v) => update({ wm: v }))(close)}
                </>
              ) : null}
            </>
          )}
        </Drop>

        {facets ? (
          <>
            <Drop text="Role" value={f.role ? label(ROLE_FAMILY_LABELS, f.role) : undefined} active={!!f.role} wide>
              {single(facets.role_family, ROLE_FAMILY_LABELS, f.role, "All roles", (v) => update({ role: v }))}
            </Drop>
            <Drop text="Seniority" value={f.level ? label(SENIORITY_LABELS, f.level) : undefined} active={!!f.level}>
              {single(facets.seniority, SENIORITY_LABELS, f.level, "Any level", (v) => update({ level: v }))}
            </Drop>
            <Drop text="Engagement" value={f.eng ? label(ENGAGEMENT_LABELS, f.eng) : undefined} active={!!f.eng}>
              {single(facets.engagement, ENGAGEMENT_LABELS, f.eng, "Any", (v) => update({ eng: v }))}
            </Drop>
          </>
        ) : null}

        <Drop text="Location" value={f.country ? countryName(f.country) : f.location || undefined} active={!!f.country || !!f.location} wide>
          {(close) => (
            <>
              <div className="p-2">
                <label htmlFor="f-loc" className="sr-only">Location contains</label>
                <input id="f-loc" type="search" value={locInput} onChange={(e) => setLocInput(e.target.value)} placeholder="Texas, Bengaluru, Remote" className={inputCls} />
              </div>
              <span className="px-3 pt-1 pb-1 text-[11px] font-bold uppercase tracking-[0.06em] text-muted">Country</span>
              <Opt on={!f.country} onClick={() => { update({ country: "" }); close(); }}>All countries</Opt>
              {(countries ?? []).map((c) => (
                <Opt key={c.name} on={f.country === c.name} count={c.count} onClick={() => { update({ country: c.name }); close(); }}>{countryName(c.name)}</Opt>
              ))}
            </>
          )}
        </Drop>

        <Drop text="Signals" value={signals ? String(signals) : undefined} active={signals > 0} wide>
          {() => (
            <>
              {facets ? <Opt on={f.tech} count={facets.tech} onClick={() => update({ tech: f.tech ? "" : "1" })}>Tech roles only</Opt> : null}
              <Opt on={f.applyEmail} onClick={() => update({ email: f.applyEmail ? "" : "1" })}>Recruiter email in the post</Opt>
              <Opt on={f.vendor} onClick={() => update({ vendor: f.vendor ? "" : "1" })}>Company in our contact sheet</Opt>
              <Opt on={f.hasSalary} onClick={() => update({ salary: f.hasSalary ? "" : "1" })}>Salary given</Opt>
              <Opt on={f.unique} onClick={() => update({ unique: f.unique ? "" : "1" })}>One posting per opening</Opt>
            </>
          )}
        </Drop>

        <Drop text="Source" value={f.source ? SOURCE_NAMES[f.source] ?? f.source : undefined} active={!!f.source}>
          {(close) => (
            <>
              <Opt on={!f.source} onClick={() => { update({ source: "" }); close(); }}>All sources</Opt>
              {Object.entries(SOURCE_NAMES).map(([k, v]) => <Opt key={k} on={f.source === k} onClick={() => { update({ source: k }); close(); }}>{v}</Opt>)}
            </>
          )}
        </Drop>

        {activeCount ? (
          <button type="button" onClick={clearAll} className="inline-flex items-center gap-1.5 h-10 px-3 rounded-full border-0 bg-transparent text-[13px] font-semibold text-brand cursor-pointer hover:underline">
            <Icon name="close" size={14} />Clear all ({activeCount})
          </button>
        ) : null}
      </div>
    </section>
  );
}
'@
$jobs = @'
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { fetchIntelFacets, fetchJobCountries, fetchJobs, fetchJobTypes } from "../api";
import JobPanel from "../components/JobPanel";
import JobFilters, { POSTED, type JobFilterState } from "../components/jobs/JobFilters";
import { JobCard, JobRow, JobTable } from "../components/jobs/JobResults";
import { Button, EmptyState, ErrorState, Icon, PageHeader, Pagination, Segmented, Skeleton } from "../components/kit";
import { sourceName } from "../components/ui";
import { ENGAGEMENT_LABELS, JOB_TYPE_LABELS, label, ROLE_FAMILY_LABELS, SENIORITY_LABELS, WORKPLACE_LABELS } from "../lib/format";

const PAGE_SIZE = 24; // divisible by 2 and 3 so card rows end full
type View = "cards" | "table" | "split";

/** True on screens wide enough for the list + detail view side by side. */
function useWide(): boolean {
  const query = "(min-width: 1180px)";
  const [wide, setWide] = useState(() => typeof window !== "undefined" && window.matchMedia(query).matches);
  useEffect(() => {
    const m = window.matchMedia(query);
    const on = () => setWide(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return wide;
}

export default function Jobs() {
  const [params, setParams] = useSearchParams();
  const get = (k: string) => params.get(k) ?? "";
  const q = get("q");
  const f: JobFilterState = {
    location: get("location"), country: get("country"), hasSalary: get("salary") === "1", posted: get("posted"),
    types: get("type").split(",").filter(Boolean), remote: get("remote") === "1", applyEmail: get("email") === "1",
    vendor: get("vendor") === "1", tech: get("tech") === "1", role: get("role"), wm: get("wm"), eng: get("eng"),
    level: get("level"), unique: get("unique") === "1", elig: get("elig").split(",").filter(Boolean), source: get("source"),
  };
  const selected = Number(get("job")) || null;
  const page = Math.max(1, Number(get("page") || "1") || 1);
  const wide = useWide();
  const viewParam = (get("view") || "cards") as View;
  const view: View = viewParam === "split" && !wide ? "cards" : viewParam;
  // Text inputs update the URL after a short pause, so we don't call the API on every key press.
  const [qInput, setQInput] = useState(q);
  const [locInput, setLocInput] = useState(f.location);
  useEffect(() => setQInput(q), [q]); // top-bar search navigates here with a new ?q=

  const update = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    if (!("page" in changes) && !("job" in changes) && !("view" in changes)) {
      next.delete("page"); // filters changed -> back to page 1
      next.delete("job");
    }
    setParams(next, { replace: true });
  };

  useEffect(() => {
    const t = setTimeout(() => {
      if (qInput !== q || locInput !== f.location) update({ q: qInput.trim(), location: locInput.trim() });
    }, 350);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qInput, locInput]);

  const jobs = useQuery({
    queryKey: ["jobs", { q, ...f, page }],
    queryFn: () =>
      fetchJobs({
        q, source: f.source, location: f.location, country: f.country, hasSalary: f.hasSalary, page, pageSize: PAGE_SIZE,
        jobTypes: f.types, postedDays: f.posted ? Number(f.posted) : undefined, remote: f.remote, applyEmail: f.applyEmail, vendor: f.vendor,
        tech: f.tech, roleFamilies: f.role ? [f.role] : [], workModels: f.wm ? [f.wm] : [], engagements: f.eng ? [f.eng] : [],
        seniorities: f.level ? [f.level] : [], unique: f.unique, eligibility: f.elig.join(","),
      }),
    placeholderData: keepPreviousData,
  });
  const countries = useQuery({ queryKey: ["job-countries"], queryFn: fetchJobCountries, staleTime: 5 * 60_000 });
  const typeCounts = useQuery({ queryKey: ["job-types"], queryFn: fetchJobTypes, staleTime: 5 * 60_000 });
  const typeCount = (t: string) => typeCounts.data?.find((c) => c.name === t)?.count;
  const facets = useQuery({ queryKey: ["intel-facets"], queryFn: fetchIntelFacets, staleTime: 10 * 60_000, retry: false });

  // Removable chips for every active filter.
  const chips: { key: string; text: string; clear: Record<string, string> }[] = [
    ...f.elig.map((e) => ({ key: `elig-${e}`, text: `India: ${e}`, clear: { elig: f.elig.filter((x) => x !== e).join(",") } })),
    ...(f.posted ? [{ key: "posted", text: POSTED.find((p) => p.value === f.posted)?.label ?? `Last ${f.posted} days`, clear: { posted: "" } }] : []),
    ...f.types.map((t) => ({ key: `type-${t}`, text: JOB_TYPE_LABELS[t] ?? t, clear: { type: f.types.filter((x) => x !== t).join(",") } })),
    ...(f.remote ? [{ key: "remote", text: "Listing remote", clear: { remote: "" } }] : []),
    ...(f.wm ? [{ key: "wm", text: `Work model: ${label(WORKPLACE_LABELS, f.wm)}`, clear: { wm: "" } }] : []),
    ...(f.tech ? [{ key: "tech", text: "Tech only", clear: { tech: "" } }] : []),
    ...(f.role ? [{ key: "role", text: label(ROLE_FAMILY_LABELS, f.role), clear: { role: "" } }] : []),
    ...(f.level ? [{ key: "level", text: label(SENIORITY_LABELS, f.level), clear: { level: "" } }] : []),
    ...(f.eng ? [{ key: "eng", text: `Engagement: ${label(ENGAGEMENT_LABELS, f.eng)}`, clear: { eng: "" } }] : []),
    ...(f.location ? [{ key: "location", text: `Location: ${f.location}`, clear: { location: "" } }] : []),
    ...(f.country ? [{ key: "country", text: `Country: ${f.country}`, clear: { country: "" } }] : []),
    ...(f.applyEmail ? [{ key: "email", text: "Recruiter email", clear: { email: "" } }] : []),
    ...(f.vendor ? [{ key: "vendor", text: "In contact sheet", clear: { vendor: "" } }] : []),
    ...(f.hasSalary ? [{ key: "salary", text: "Salary given", clear: { salary: "" } }] : []),
    ...(f.unique ? [{ key: "unique", text: "One per opening", clear: { unique: "" } }] : []),
    ...(f.source ? [{ key: "source", text: `Source: ${sourceName(f.source)}`, clear: { source: "" } }] : []),
  ];

  const data = jobs.data;
  const from = data && data.total > 0 ? (data.page - 1) * data.page_size + 1 : 0;
  const to = data ? Math.min(data.page * data.page_size, data.total) : 0;
  const shown = selected ?? data?.items[0]?.id ?? null;
  const goPage = (p: number) => { update({ page: String(p), job: "" }); window.scrollTo({ top: 0 }); };

  return (
    <>
      <PageHeader
        title="Job Explorer"
        subtitle={data ? `${data.total.toLocaleString()} jobs match \u00B7 newest first` : "Every collected job, read by AI for engagement, W2/C2C, citizenship and India eligibility"}
        actions={(
          <Segmented<View>
            label="Results view"
            value={view}
            onChange={(v) => update({ view: v === "cards" ? "" : v })}
            options={[
              { value: "cards", label: <><Icon name="grid" size={15} />Cards</> },
              { value: "table", label: <><Icon name="list" size={15} />Table</> },
              ...(wide ? [{ value: "split" as View, label: <><Icon name="layers" size={15} />Split</> }] : []),
            ]}
          />
        )}
      />

      <label className="flex items-center gap-2.5 h-12 px-4 rounded-full bg-white border border-line-strong focus-within:border-brand focus-within:ring-2 focus-within:ring-brand/20">
        <Icon name="search" size={18} className="text-muted" />
        <span className="sr-only">Search title, skills or company</span>
        <input type="search" value={qInput} onChange={(e) => setQInput(e.target.value)} placeholder="Search title, skills or company, e.g. Salesforce, data engineer"
          className="flex-1 min-w-0 border-0 outline-none bg-transparent text-[15px] text-ink placeholder:text-subtle" />
      </label>

      <JobFilters
        f={f} update={update} facets={facets.data} countries={countries.data} typeCount={typeCount}
        locInput={locInput} setLocInput={setLocInput} activeCount={chips.length}
      />

      <div className="flex flex-col gap-4">
        <section aria-labelledby="results" className="min-w-0 w-full flex flex-col gap-4">
          <h2 id="results" className="m-0 text-sm font-semibold text-muted">
            {data ? (data.total > 0 ? <>Showing <span className="text-ink tnum">{from}{"\u2013"}{to}</span> of <span className="text-ink tnum">{data.total.toLocaleString()}</span></> : "No jobs match these filters") : "Loading jobs\u2026"}
          </h2>

          {jobs.isError ? <ErrorState error={jobs.error} onRetry={() => jobs.refetch()} /> : null}

          {jobs.isLoading ? (
            <div className="grid grid-cols-[repeat(auto-fill,minmax(280px,1fr))] gap-4">
              {Array.from({ length: 6 }, (_, i) => (
                <div key={i} className="bg-white border border-line rounded-2xl p-5 flex flex-col gap-3"><Skeleton className="h-10 w-10" /><Skeleton className="h-5 w-4/5" /><Skeleton className="h-4 w-2/3" /></div>
              ))}
            </div>
          ) : null}

          {data && data.total === 0 ? (
            <div className="bg-white border border-line rounded-2xl">
              <EmptyState title="No jobs match these filters" action={chips.length ? <Button onClick={() => update(Object.assign({ q: "" }, ...chips.map((c) => Object.fromEntries(Object.keys(c.clear).map((k) => [k, ""])))))}>Clear all filters</Button> : undefined}>
                Try removing a filter or searching for a broader skill.
              </EmptyState>
            </div>
          ) : null}

          {data && data.items.length ? (
            <div className={`@container ${jobs.isFetching ? "opacity-70 transition-opacity" : ""}`}>
              {view === "cards" ? (
                <div className="grid gap-4 grid-cols-1 @[540px]:grid-cols-2 @[800px]:grid-cols-3 @[1180px]:grid-cols-4">
                  {data.items.map((j) => <JobCard key={j.id} j={j} />)}
                </div>
              ) : null}
              {view === "table" ? <JobTable items={data.items} /> : null}
              {view === "split" ? (
                <div className="flex gap-4 items-start">
                  <ul className="m-0 p-0 list-none w-[40%] shrink-0 flex flex-col gap-2.5">
                    {data.items.map((j) => (
                      <li key={j.id}>
                        <JobRow j={j} active={j.id === shown} onSelect={(e) => {
                          if (e.metaKey || e.ctrlKey || e.shiftKey) return; // new tab: full page
                          e.preventDefault();
                          update({ job: String(j.id) });
                        }} />
                      </li>
                    ))}
                  </ul>
                  {shown ? <div className="flex-1 min-w-0 sticky top-20 max-h-[calc(100vh-96px)] overflow-y-auto rounded-2xl"><JobPanel id={shown} /></div> : null}
                </div>
              ) : null}
            </div>
          ) : null}

          {data ? (
            <Pagination page={data.page} pages={data.pages} onPage={goPage} summary={`Page ${data.page.toLocaleString()} of ${Math.max(1, data.pages).toLocaleString()}`} />
          ) : null}
        </section>
      </div>
    </>
  );
}
'@
[System.IO.File]::WriteAllText((Join-Path $root $files[0]), ($filters -replace "`r?`n", "`n"), $utf8)
[System.IO.File]::WriteAllText((Join-Path $root $files[1]), ($jobs -replace "`r?`n", "`n"), $utf8)

$gi = Join-Path $root '.gitignore'
$line = '.theme-backup-*/'
if (-not (Test-Path $gi) -or -not ((Get-Content $gi) -contains $line)) { Add-Content -Path $gi -Value $line }

Write-Host ""
Write-Host "Horizontal filter bar lag gaya (Job Explorer)." -ForegroundColor Green
Write-Host "Browser me http://localhost:5173/jobs par Ctrl+Shift+R dabao."
Write-Host "Backup: $backup" -ForegroundColor DarkGray
Write-Host "Undo  : powershell -ExecutionPolicy Bypass -File .\Apply-Filter-Bar.ps1 -Restore" -ForegroundColor DarkGray
