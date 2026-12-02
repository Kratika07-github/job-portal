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
        <div className={`fixed inset-x-3 bottom-3 max-h-[70vh] sm:absolute sm:inset-x-auto sm:bottom-auto sm:left-0 sm:top-[calc(100%+6px)] z-40 ${wide ? "sm:w-80" : "sm:w-64"} sm:max-h-80 overflow-y-auto p-1.5 rounded-2xl bg-white border border-line shadow-[var(--shadow-pop)] flex flex-col`}>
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
export default function JobFilters({ f, update, facets, countries, typeCount, locInput, setLocInput, activeCount, showSource = false }: {
  f: JobFilterState;
  update: (changes: Record<string, string>) => void;
  facets: IntelFacets | undefined;
  countries: NameCount[] | undefined;
  typeCount: (t: string) => number | undefined;
  locInput: string;
  setLocInput: (v: string) => void;
  activeCount: number;
  showSource?: boolean; // the Source filter is for admins only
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

        {showSource ? (
        <Drop text="Source" value={f.source ? SOURCE_NAMES[f.source] ?? f.source : undefined} active={!!f.source}>
          {(close) => (
            <>
              <Opt on={!f.source} onClick={() => { update({ source: "" }); close(); }}>All sources</Opt>
              {Object.entries(SOURCE_NAMES).map(([k, v]) => <Opt key={k} on={f.source === k} onClick={() => { update({ source: k }); close(); }}>{v}</Opt>)}
            </>
          )}
        </Drop>
        ) : null}

        {activeCount ? (
          <button type="button" onClick={clearAll} className="inline-flex items-center gap-1.5 h-10 px-3 rounded-full border-0 bg-transparent text-[13px] font-semibold text-brand cursor-pointer hover:underline">
            <Icon name="close" size={14} />Clear all ({activeCount})
          </button>
        ) : null}
      </div>
    </section>
  );
}