import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { fetchIntelFacets, fetchJobCountries, fetchJobs, fetchJobTypes } from "../api";
import { EligibilityBadge } from "../components/Eligibility";
import JobPanel from "../components/JobPanel";
import { ErrorBox, PageHeader } from "../components/ui";
import {
  ELIGIBILITY_FILTER_LABELS, ENGAGEMENT_LABELS, formatSalary, JOB_TYPE_LABELS, label, locationText, ROLE_FAMILY_LABELS, SENIORITY_LABELS, timeAgo,
  WORKPLACE_LABELS,
} from "../lib/format";

const PAGE_SIZE = 25;
const SOURCES = [
  { value: "", label: "All" },
  { value: "himalayas", label: "Himalayas" },
  { value: "jobicy", label: "Jobicy" },
  { value: "remoteok", label: "RemoteOK" },
  { value: "greenhouse", label: "Greenhouse" },
  { value: "lever", label: "Lever" },
  { value: "ashby", label: "Ashby" },
  { value: "workday", label: "Workday" },
  { value: "smartrecruiters", label: "SmartRecruiters" },
  { value: "oracle", label: "Oracle" },
  { value: "eightfold", label: "Eightfold" },
  { value: "jibe", label: "Jibe (iCIMS)" },
  { value: "phenom", label: "Phenom" },
  { value: "successfactors", label: "SuccessFactors" },
  { value: "radancy", label: "Radancy" },
  { value: "careerpage", label: "Careers page" },
  { value: "sitemap", label: "Careers sitemap" },
  { value: "workable_board", label: "Workable (company page)" },
  { value: "dayforce", label: "Dayforce" },
  { value: "cybercoders", label: "CyberCoders" },
  { value: "healthcaresupport", label: "HealthCare Support" },
  { value: "adeccogroup", label: "Adecco Group sites" },
  { value: "judge", label: "Judge Group" },
  { value: "avionte", label: "Avionte" },
  { value: "amazon", label: "Amazon" },
  { value: "gem", label: "Gem" },
  { value: "kpmg", label: "KPMG US" },
  { value: "techmahindra", label: "Tech Mahindra" },
  { value: "gdkn", label: "GDKN" },
  { value: "haley", label: "Haley job boards" },
  { value: "personio", label: "Personio" },
  { value: "teamtailor", label: "Teamtailor" },
  { value: "breezy", label: "Breezy HR" },
  { value: "bamboohr", label: "BambooHR" },
  { value: "rippling", label: "Rippling" },
  { value: "apple", label: "Apple" },
  { value: "paylocity", label: "Paylocity boards" },
  { value: "atlassian", label: "Atlassian" },
  { value: "collabera", label: "Collabera" },
  { value: "workable", label: "Workable" },
  { value: "recruitee", label: "Recruitee" },
  { value: "weworkremotely", label: "We Work Remotely" },
  { value: "workingnomads", label: "Working Nomads" },
  { value: "hnhiring", label: "HN Who is hiring" },
];

const POSTED = [
  { value: "", label: "Any time" },
  { value: "1", label: "Today" },
  { value: "2", label: "Last 2 days" },
  { value: "7", label: "Last 7 days" },
];
const JOB_TYPES = ["full_time", "contract", "contract_to_hire", "part_time", "internship", "none"];

/** True on screens wide enough for the list + detail view side by side. */
function useWide(): boolean {
  const query = "(min-width: 1100px)";
  const [wide, setWide] = useState(() => typeof window !== "undefined" && window.matchMedia(query).matches);
  useEffect(() => {
    const m = window.matchMedia(query);
    const on = () => setWide(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return wide;
}

const pill = (on: boolean) =>
  `min-h-10 px-3.5 rounded-full text-[13px] font-semibold cursor-pointer border ${
    on ? "border-brand bg-brand text-white" : "border-[#D0D5DD] bg-white text-body"
  }`;

/** "Job type ▾" button with a list of check boxes (job types, then Remote). */
function JobTypeMenu({
  types, remote, count, onToggle, onRemote, onClear,
}: {
  types: string[];
  remote: boolean;
  count: (t: string) => number | undefined;
  onToggle: (t: string) => void;
  onRemote: (on: boolean) => void;
  onClear: () => void;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  const chosen = [...types.map((t) => JOB_TYPE_LABELS[t]), ...(remote ? ["Remote"] : [])];
  const summary = chosen.length === 0 ? "All" : chosen.length <= 2 ? chosen.join(", ") : `${chosen.length} selected`;
  const row = "flex items-center gap-2.5 min-h-10 px-3 rounded-lg text-sm text-body cursor-pointer hover:bg-[#F2F4F7]";
  const num = (t: string) => {
    const n = count(t);
    return n != null ? <span className="ml-auto text-xs text-muted">{n.toLocaleString()}</span> : null;
  };

  return (
    <div ref={box} className="relative flex flex-col gap-1.5">
      <span id="type-label" className="text-[13px] font-medium text-body">Job type</span>
      <button
        type="button"
        aria-haspopup="true"
        aria-expanded={open}
        aria-controls="type-menu"
        aria-describedby="type-label"
        onClick={() => setOpen(!open)}
        className={`min-h-11 min-w-[220px] box-border px-3 flex items-center justify-between gap-3 border rounded-lg text-sm bg-white cursor-pointer ${
          chosen.length ? "border-brand text-brand font-semibold" : "border-[#D0D5DD] text-body"
        }`}
      >
        <span>{summary}</span>
        <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className={open ? "rotate-180" : ""}>
          <path d="M6 9l6 6 6-6" />
        </svg>
      </button>
      {open ? (
        <div id="type-menu" className="absolute top-full left-0 mt-1.5 z-20 w-[280px] bg-white border border-line rounded-xl shadow-lg p-2 flex flex-col">
          <fieldset className="m-0 p-0 border-0 flex flex-col">
            <legend className="px-3 pt-1 pb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">Type</legend>
            {JOB_TYPES.map((t) => (
              <label key={t} className={row}>
                <input type="checkbox" checked={types.includes(t)} onChange={() => onToggle(t)} className="w-[18px] h-[18px] accent-brand" />
                {JOB_TYPE_LABELS[t]}
                {num(t)}
              </label>
            ))}
          </fieldset>
          <div className="my-1.5 border-t border-line-soft" />
          <fieldset className="m-0 p-0 border-0 flex flex-col">
            <legend className="px-3 pt-1 pb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">Work mode</legend>
            <label className={row}>
              <input type="checkbox" checked={remote} onChange={(e) => onRemote(e.target.checked)} className="w-[18px] h-[18px] accent-brand" />
              Remote
              {num("remote")}
            </label>
          </fieldset>
          {chosen.length ? (
            <button
              type="button"
              onClick={onClear}
              className="mt-1.5 self-start min-h-10 px-3 text-sm font-semibold text-brand bg-transparent border-0 cursor-pointer"
            >
              Clear
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export default function Jobs() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const source = params.get("source") ?? "";
  const location = params.get("location") ?? "";
  const country = params.get("country") ?? "";
  const hasSalary = params.get("salary") === "1";
  const posted = params.get("posted") ?? "";
  const types = (params.get("type") ?? "").split(",").filter(Boolean);
  const remote = params.get("remote") === "1";
  const applyEmail = params.get("email") === "1";
  const vendor = params.get("vendor") === "1";
  // Agent 2 (Job Intelligence) filters
  const tech = params.get("tech") === "1";
  const role = params.get("role") ?? "";
  const wm = params.get("wm") ?? "";
  const eng = params.get("eng") ?? "";
  const level = params.get("level") ?? "";
  // One posting per opening by default (copies of the same job on other sites are hidden); "all=1" lists every posting
  const showAll = params.get("all") === "1";
  const unique = !showAll;
  // Agent 3: India eligibility label(s), comma-separated
  const elig = params.get("elig") ?? "";
  const selected = Number(params.get("job") ?? "") || null;
  const page = Math.max(1, Number(params.get("page") ?? "1") || 1);
  const wide = useWide();
  const [moreOpen, setMoreOpen] = useState(Boolean(source || hasSalary));

  // Text inputs update the URL after a short pause, so we don't call the API on every key press.
  const [qInput, setQInput] = useState(q);
  const [locInput, setLocInput] = useState(location);

  const update = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    if (!("page" in changes) && !("job" in changes)) {
      next.delete("page"); // filters changed -> back to page 1
      next.delete("job");
    }
    setParams(next, { replace: true });
  };

  useEffect(() => {
    const t = setTimeout(() => {
      if (qInput !== q || locInput !== location) update({ q: qInput.trim(), location: locInput.trim() });
    }, 350);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qInput, locInput]);

  const jobs = useQuery({
    queryKey: ["jobs", { q, source, location, country, hasSalary, posted, types, remote, applyEmail, vendor, tech, role, wm, eng, level, unique, elig, page }],
    queryFn: () =>
      fetchJobs({
        q, source, location, country, hasSalary, page, pageSize: PAGE_SIZE,
        jobTypes: types, postedDays: posted ? Number(posted) : undefined, remote, applyEmail, vendor,
        tech, roleFamilies: role ? [role] : [], workModels: wm ? [wm] : [], engagements: eng ? [eng] : [],
        seniorities: level ? [level] : [], unique, eligibility: elig,
      }),
    placeholderData: keepPreviousData,
  });
  const countries = useQuery({ queryKey: ["job-countries"], queryFn: fetchJobCountries, staleTime: 5 * 60_000 });
  const typeCounts = useQuery({ queryKey: ["job-types"], queryFn: fetchJobTypes, staleTime: 5 * 60_000 });
  const typeCount = (t: string) => typeCounts.data?.find((c) => c.name === t)?.count;
  const facets = useQuery({ queryKey: ["intel-facets"], queryFn: fetchIntelFacets, staleTime: 10 * 60_000, retry: false });
  const intelOn = Boolean(tech || role || wm || eng || level || showAll || elig);
  const eligFacets = facets.data?.eligibility ?? [];
  const salesCount = eligFacets.filter((o) => o.name === "Eligible" || o.name === "Likely").reduce((n, o) => n + o.count, 0);
  const eligOptions = eligFacets.length ? [{ name: "Eligible,Likely", count: salesCount }, ...eligFacets] : [];

  const toggleType = (t: string) => {
    const next = types.includes(t) ? types.filter((x) => x !== t) : [...types, t];
    update({ type: next.join(",") });
  };

  const data = jobs.data;
  const from = data && data.total > 0 ? (data.page - 1) * data.page_size + 1 : 0;
  const to = data ? Math.min(data.page * data.page_size, data.total) : 0;
  // On wide screens the first job of the page is shown until another one is picked.
  const shown = selected ?? data?.items[0]?.id ?? null;

  return (
    <>
      <PageHeader title="Jobs" subtitle={data ? (showAll ? `${data.total.toLocaleString()} postings, copies of the same job included` : `${data.total.toLocaleString()} jobs, each shown once (copies on other sites are hidden)`) : "All collected jobs"} />

      <section aria-label="Filters" className="bg-white border border-line rounded-xl p-4 flex flex-col gap-4">
        <div className="flex flex-wrap items-end gap-4">
          <div className="flex-[2_1_240px] flex flex-col gap-1.5">
            <label htmlFor="q" className="text-[13px] font-medium text-body">Search title, skills or company</label>
            <input
              id="q"
              type="search"
              value={qInput}
              onChange={(e) => setQInput(e.target.value)}
              placeholder="e.g. Salesforce, data engineer"
              className="min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white"
            />
          </div>
          <div className="flex-[1_1_200px] flex flex-col gap-1.5">
            <label htmlFor="loc" className="text-[13px] font-medium text-body">Location contains</label>
            <input
              id="loc"
              type="search"
              value={locInput}
              onChange={(e) => setLocInput(e.target.value)}
              placeholder="e.g. Texas, Bengaluru, Remote"
              className="min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white"
            />
          </div>
          <div className="flex-[1_1_200px] flex flex-col gap-1.5">
            <label htmlFor="country" className="text-[13px] font-medium text-body">Country</label>
            <select
              id="country"
              value={country}
              onChange={(e) => update({ country: e.target.value })}
              className="min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white"
            >
              <option value="">All countries</option>
              {(countries.data ?? []).map((c) => (
                <option key={c.name} value={c.name}>
                  {c.name === "unknown" ? "Not known" : c.name === "Multiple" ? "Several countries" : c.name} ({c.count.toLocaleString()})
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="flex flex-wrap items-end gap-4">
          <div className="flex flex-col gap-1.5">
            <label htmlFor="posted" className="text-[13px] font-medium text-body">Posted</label>
            <select
              id="posted"
              value={posted}
              onChange={(e) => update({ posted: e.target.value })}
              className={`min-h-11 min-w-[180px] box-border px-3 border rounded-lg text-sm bg-white ${
                posted ? "border-brand text-brand font-semibold" : "border-[#D0D5DD]"
              }`}
            >
              {POSTED.map((p) => (
                <option key={p.label} value={p.value}>{p.label}</option>
              ))}
            </select>
          </div>
          <JobTypeMenu
            types={types}
            remote={remote}
            count={typeCount}
            onToggle={toggleType}
            onRemote={(on) => update({ remote: on ? "1" : "" })}
            onClear={() => update({ type: "", remote: "" })}
          />
          <button
            type="button"
            aria-pressed={applyEmail}
            onClick={() => update({ email: applyEmail ? "" : "1" })}
            title="Only jobs whose post gives an e-mail address to send a resume to"
            className={`inline-flex items-center gap-2 min-h-11 px-4 rounded-lg border text-sm font-semibold ${
              applyEmail ? "border-brand bg-brand text-white" : "border-[#D0D5DD] bg-white text-body hover:border-brand"
            }`}
          >
            <span aria-hidden="true">✉</span>
            Recruiter email
          </button>
          <button
            type="button"
            aria-pressed={vendor}
            onClick={() => update({ vendor: vendor ? "" : "1" })}
            title="Only jobs of companies in Ziventra's contact sheet (vendors, end clients, integrators, MSPs)"
            className={`inline-flex items-center gap-2 min-h-11 px-4 rounded-lg border text-sm font-semibold ${
              vendor ? "border-brand bg-brand text-white" : "border-[#D0D5DD] bg-white text-body hover:border-brand"
            }`}
          >
            <span aria-hidden="true">👤</span>
            Company contacts
          </button>
        </div>

        {facets.data ? (
          <div role="group" aria-label="Job insights filters" className="flex flex-wrap items-end gap-4 pt-1 border-t border-line-soft">
            <button
              type="button"
              aria-pressed={tech}
              onClick={() => update({ tech: tech ? "" : "1" })}
              title="Only tech roles (read from the title and the post)"
              className={`inline-flex items-center gap-2 min-h-11 px-4 rounded-lg border text-sm font-semibold ${
                tech ? "border-brand bg-brand text-white" : "border-[#D0D5DD] bg-white text-body hover:border-brand"
              }`}
            >
              Tech only
            </button>
            {eligOptions.length ? (
              <IntelSelect
                id="f-elig" name="India eligibility" value={elig} onChange={(v) => update({ elig: v })}
                options={eligOptions} labels={ELIGIBILITY_FILTER_LABELS} all="Any"
              />
            ) : null}
            <IntelSelect
              id="f-role" name="Role" value={role} onChange={(v) => update({ role: v })}
              options={facets.data.role_family} labels={ROLE_FAMILY_LABELS} all="All roles"
            />
            <IntelSelect
              id="f-level" name="Level" value={level} onChange={(v) => update({ level: v })}
              options={facets.data.seniority} labels={SENIORITY_LABELS} all="Any level"
            />
            <IntelSelect
              id="f-eng" name="Engagement (from the post)" value={eng} onChange={(v) => update({ eng: v })}
              options={facets.data.engagement} labels={ENGAGEMENT_LABELS} all="Any"
            />
            <IntelSelect
              id="f-wm" name="Work model (from the post)" value={wm} onChange={(v) => update({ wm: v })}
              options={facets.data.work_model} labels={WORKPLACE_LABELS} all="Any"
            />
            <label className="flex items-center gap-2.5 min-h-11 text-sm text-body cursor-pointer">
              <input
                type="checkbox"
                checked={showAll}
                onChange={(e) => update({ all: e.target.checked ? "1" : "", unique: "" })}
                className="w-[18px] h-[18px] accent-brand"
              />
              Also show copies of the same job on other sites
            </label>
            {intelOn ? (
              <button
                type="button"
                onClick={() => update({ tech: "", role: "", wm: "", eng: "", level: "", unique: "", all: "", elig: "" })}
                className="min-h-11 text-sm font-semibold text-brand bg-transparent border-0 cursor-pointer"
              >
                Clear
              </button>
            ) : null}
          </div>
        ) : null}

        <div className="flex flex-col gap-3">
          <button
            type="button"
            aria-expanded={moreOpen}
            aria-controls="more-filters"
            onClick={() => setMoreOpen(!moreOpen)}
            className="self-start inline-flex items-center gap-1.5 min-h-10 text-sm font-semibold text-brand bg-transparent border-0 p-0 cursor-pointer"
          >
            <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className={moreOpen ? "rotate-180" : ""}>
              <path d="M6 9l6 6 6-6" />
            </svg>
            {moreOpen ? "Fewer filters" : "More filters"}
            {source || hasSalary ? <span className="text-muted font-normal">({[source && "source", hasSalary && "salary"].filter(Boolean).join(", ")} on)</span> : null}
          </button>
          {moreOpen ? (
            <div id="more-filters" className="flex flex-wrap items-end gap-4">
              <div className="flex-[3_1_320px] flex flex-col gap-1.5">
                <span id="src-label" className="text-[13px] font-medium text-body">Source</span>
                <div role="group" aria-labelledby="src-label" className="flex flex-wrap gap-2">
                  {SOURCES.map((s) => (
                    <button key={s.label} type="button" aria-pressed={source === s.value} onClick={() => update({ source: s.value })} className={pill(source === s.value)}>
                      {s.label}
                    </button>
                  ))}
                </div>
              </div>
              <label className="flex-[1_1_160px] flex items-center gap-2.5 min-h-11 text-sm text-body cursor-pointer">
                <input
                  type="checkbox"
                  checked={hasSalary}
                  onChange={(e) => update({ salary: e.target.checked ? "1" : "" })}
                  className="w-[18px] h-[18px] accent-brand"
                />
                Only jobs with salary
              </label>
            </div>
          ) : null}
        </div>
      </section>

      {jobs.isError ? <ErrorBox error={jobs.error} /> : null}

      <div className={`flex gap-5 items-start ${wide ? "" : "flex-col"}`}>
        <section aria-labelledby="results" className={`${wide ? "w-[40%] shrink-0" : "w-full"} flex flex-col gap-3`}>
          <h2 id="results" className="m-0 text-sm font-semibold text-body">
            {data ? (data.total > 0 ? `Showing ${from}–${to} of ${data.total.toLocaleString()}` : "No jobs match these filters") : "Loading…"}
            <span className="font-normal text-muted"> · newest first</span>
          </h2>

          <ul className={`list-none m-0 p-0 flex flex-col gap-2.5 ${jobs.isFetching ? "opacity-70" : ""}`}>
            {data?.items.map((job) => {
              const on = wide && job.id === shown;
              const salary = formatSalary(job.salary_min, job.salary_max, job.currency, job.salary_period);
              return (
                <li key={job.id}>
                  <Link
                    to={`/jobs/${job.id}`}
                    aria-current={on ? "true" : undefined}
                    onClick={(e) => {
                      if (!wide || e.metaKey || e.ctrlKey || e.shiftKey) return; // small screens and new tabs: the full page
                      e.preventDefault();
                      update({ job: String(job.id) });
                    }}
                    className={`block no-underline bg-white rounded-xl p-4 border ${
                      on ? "border-brand ring-1 ring-brand" : "border-line hover:border-[#B2C2F5]"
                    }`}
                  >
                    <span className="block text-[15px] font-semibold leading-snug text-brand">{job.title ?? "(no title)"}</span>
                    <span className="block mt-1 text-sm font-medium text-ink">{job.company ?? "Company not given"}</span>
                    <span className="block mt-1 text-[13px] text-muted">
                      {locationText(job.location_raw, job.countries_allowed)} · {timeAgo(job.posted_at)}
                    </span>
                    <span className="flex flex-wrap gap-1.5 mt-2.5">
                      <EligibilityBadge label={job.eligibility} />
                      {job.job_type ? <span className="px-2 py-0.5 rounded-md bg-[#F2F4F7] text-xs font-medium text-body">{JOB_TYPE_LABELS[job.job_type]}</span> : null}
                      {job.workplace_type ? <span className="px-2 py-0.5 rounded-md bg-[#F2F4F7] text-xs font-medium text-body">{WORKPLACE_LABELS[job.workplace_type]}</span> : null}
                      {salary !== "—" ? <span className="px-2 py-0.5 rounded-md bg-[#E7F6EC] text-xs font-medium text-[#11692F]">{salary}</span> : null}
                      {job.has_apply_email ? <span className="px-2 py-0.5 rounded-md bg-[#EEF2FF] text-xs font-medium text-brand">✉ Email to apply</span> : null}
                      {job.has_vendor_contact ? <span className="px-2 py-0.5 rounded-md bg-[#ECFDF5] text-xs font-medium text-[#047857]">👤 Contacts</span> : null}
                      {job.intel?.is_tech && job.intel.role_family ? <span className="px-2 py-0.5 rounded-md bg-brand-soft text-xs font-semibold text-brand-dark">{label(ROLE_FAMILY_LABELS, job.intel.role_family)}</span> : null}
                      {job.intel?.seniority ? <span className="px-2 py-0.5 rounded-md bg-[#F2F4F7] text-xs font-medium text-body">{label(SENIORITY_LABELS, job.intel.seniority)}</span> : null}
                      {!job.job_type && job.intel?.engagement ? <span className="px-2 py-0.5 rounded-md bg-[#F2F4F7] text-xs font-medium text-body">{label(ENGAGEMENT_LABELS, job.intel.engagement)}</span> : null}
                      {!job.workplace_type && job.intel?.work_model ? <span className="px-2 py-0.5 rounded-md bg-[#F2F4F7] text-xs font-medium text-body">{label(WORKPLACE_LABELS, job.intel.work_model)}</span> : null}
                      {salary === "—" && job.intel?.rate ? <span className="px-2 py-0.5 rounded-md bg-[#E7F6EC] text-xs font-medium text-[#11692F]">{job.intel.rate}</span> : null}
                      {job.intel?.duplicates ? <span className="px-2 py-0.5 rounded-md bg-[#F2F4F7] text-xs font-medium text-muted">+{job.intel.duplicates} more posting{job.intel.duplicates > 1 ? "s" : ""}</span> : null}
                    </span>
                  </Link>
                </li>
              );
            })}
          </ul>

          <nav aria-label="Pagination" className="flex justify-between items-center gap-3 py-1 text-sm text-muted">
            <span>Page {data?.page ?? page} of {data?.pages ?? 1}</span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={!data || data.page <= 1}
                onClick={() => { update({ page: String(page - 1), job: "" }); window.scrollTo({ top: 0 }); }}
                className="min-h-10 px-3.5 border border-[#D0D5DD] rounded-lg bg-white text-body text-sm cursor-pointer disabled:bg-[#F9FAFB] disabled:text-[#98A2B3] disabled:cursor-not-allowed"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={!data || data.page >= data.pages}
                onClick={() => { update({ page: String(page + 1), job: "" }); window.scrollTo({ top: 0 }); }}
                className="min-h-10 px-3.5 border border-[#D0D5DD] rounded-lg bg-white text-body text-sm cursor-pointer disabled:bg-[#F9FAFB] disabled:text-[#98A2B3] disabled:cursor-not-allowed"
              >
                Next
              </button>
            </div>
          </nav>
        </section>

        {wide && shown ? (
          <div className="flex-1 min-w-0 sticky top-6 max-h-[calc(100vh-48px)] overflow-y-auto">
            <JobPanel id={shown} />
          </div>
        ) : null}
      </div>
    </>
  );
}

function IntelSelect({ id, name, value, onChange, options, labels, all }: {
  id: string; name: string; value: string; onChange: (v: string) => void;
  options: { name: string; count: number }[]; labels: Record<string, string>; all: string;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-[13px] font-medium text-body">{name}</label>
      <select
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={`min-h-11 min-w-[160px] box-border px-3 border rounded-lg text-sm bg-white ${
          value ? "border-brand text-brand font-semibold" : "border-[#D0D5DD]"
        }`}
      >
        <option value="">{all}</option>
        {options.map((o) => (
          <option key={o.name} value={o.name}>
            {label(labels, o.name)} ({o.count.toLocaleString()})
          </option>
        ))}
      </select>
    </div>
  );
}
