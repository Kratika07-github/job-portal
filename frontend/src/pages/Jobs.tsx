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
const FILTERS_KEY = "ziventra.jobs.filtersOpen";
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
  const [filtersOpen, setFiltersOpen] = useState(() => {
    try {
      const saved = window.localStorage.getItem(FILTERS_KEY);
      return saved ? saved === "1" : window.matchMedia("(min-width: 1024px)").matches; // closed by default on phones
    } catch { return true; }
  });
  const setOpen = (v: boolean) => {
    setFiltersOpen(v);
    try { window.localStorage.setItem(FILTERS_KEY, v ? "1" : "0"); } catch { /* ignore */ }
  };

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
        subtitle={data ? `${data.total.toLocaleString()} jobs match · newest first` : "Every collected job, read by AI for engagement, W2/C2C, citizenship and India eligibility"}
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

      <div className="flex flex-col lg:flex-row gap-5 items-start">
        {filtersOpen ? (
          <div className="w-full lg:w-[272px] lg:shrink-0 lg:sticky lg:top-20 lg:max-h-[calc(100vh-96px)] lg:overflow-y-auto rounded-2xl">
            <JobFilters
              f={f} update={update} facets={facets.data} countries={countries.data} typeCount={typeCount}
              locInput={locInput} setLocInput={setLocInput} onClose={() => setOpen(false)} activeCount={chips.length}
            />
          </div>
        ) : null}

        <section aria-labelledby="results" className="flex-1 min-w-0 w-full flex flex-col gap-4">
          <div className="flex flex-wrap items-center gap-3">
            {!filtersOpen ? (
              <Button icon="filter" variant={chips.length ? "dark" : "secondary"} onClick={() => setOpen(true)} aria-controls="job-filters" aria-expanded={false}>
                Filters{chips.length ? ` · ${chips.length} on` : ""}
              </Button>
            ) : null}
            <label className="flex-1 min-w-[220px] flex items-center gap-2.5 h-11 px-3.5 rounded-xl bg-white border border-line-strong focus-within:border-brand focus-within:ring-2 focus-within:ring-brand/20">
              <Icon name="search" size={17} className="text-muted" />
              <span className="sr-only">Search title, skills or company</span>
              <input type="search" value={qInput} onChange={(e) => setQInput(e.target.value)} placeholder="Search title, skills or company, e.g. Salesforce, data engineer"
                className="flex-1 min-w-0 border-0 outline-none bg-transparent text-sm text-ink placeholder:text-subtle" />
            </label>
          </div>

          {chips.length ? (
            <div className="flex flex-wrap items-center gap-2" aria-label="Active filters">
              {chips.map((c) => (
                <button key={c.key} type="button" onClick={() => update(c.clear)} aria-label={`Remove filter ${c.text}`}
                  className="inline-flex items-center gap-1.5 min-h-8 pl-3 pr-2 rounded-lg bg-white border border-line-strong text-[13px] font-semibold text-body cursor-pointer hover:border-danger hover:text-danger">
                  {c.text}<Icon name="close" size={13} />
                </button>
              ))}
            </div>
          ) : null}

          <h2 id="results" className="m-0 text-sm font-semibold text-muted">
            {data ? (data.total > 0 ? <>Showing <span className="text-ink tnum">{from}–{to}</span> of <span className="text-ink tnum">{data.total.toLocaleString()}</span></> : "No jobs match these filters") : "Loading jobs…"}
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
