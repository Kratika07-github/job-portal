import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";

import type { IntelFacets, NameCount } from "../../api";
import { ENGAGEMENT_LABELS, JOB_TYPE_LABELS, label, ROLE_FAMILY_LABELS, SENIORITY_LABELS, WORKPLACE_LABELS } from "../../lib/format";
import { ELIGIBILITY_ORDER, VERDICT } from "../../lib/labels";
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
  const btn = useRef<HTMLButtonElement>(null);
  // the bar is one line that scrolls sideways, so the menu is placed on the page (fixed) under its button
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);
  const width = wide ? 320 : 256;
  const place = () => {
    const r = btn.current?.getBoundingClientRect();
    if (r) setPos({ top: r.bottom + 6, left: Math.max(12, Math.min(r.left, window.innerWidth - width - 12)) });
  };
  useEffect(() => {
    if (!open) return;
    place();
    const away = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    // page or bar scrolled, window resized: close rather than float away (scrolling inside the menu is fine)
    const shut = (e: Event) => { if (e.target instanceof Node && ref.current?.contains(e.target)) return; setOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    window.addEventListener("resize", shut);
    window.addEventListener("scroll", shut, true);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
      window.removeEventListener("resize", shut);
      window.removeEventListener("scroll", shut, true);
    };
  }, [open]);
  return (
    <div ref={ref} className="relative shrink-0">
      <button
        ref={btn}
        type="button"
        aria-haspopup="true"
        aria-expanded={open}
        title={value ? `${text}: ${value}` : undefined}
        onClick={() => setOpen((v) => !v)}
        className={`inline-flex items-center gap-1.5 h-9 pl-3.5 pr-2.5 rounded-full border text-[13px] font-semibold cursor-pointer whitespace-nowrap transition-colors ${
          active ? "bg-brand-soft text-brand border-brand/40" : "bg-white text-body border-line hover:border-brand/40"
        }`}
      >
        {text}
        {/* keep the button small: the chosen value goes in the tooltip, the button shows a count */}
        {value ? (
          <span title={value} className="min-w-5 h-5 px-1.5 rounded-full bg-brand text-white text-[11px] font-bold leading-5 text-center tnum">
            {/^\d+$/.test(value) ? value : 1}
          </span>
        ) : null}
        <Icon name="chevronDown" size={15} />
      </button>
      {open ? (
        <div
          style={pos ? ({ "--dd-top": `${pos.top}px`, "--dd-left": `${pos.left}px` } as CSSProperties) : undefined}
          className={`fixed inset-x-3 bottom-3 max-h-[70vh] sm:inset-x-auto sm:bottom-auto sm:top-[var(--dd-top)] sm:left-[var(--dd-left)] z-40 ${wide ? "sm:w-80" : "sm:w-64"} sm:max-h-80 overflow-y-auto p-1.5 rounded-2xl bg-white border border-line shadow-[var(--shadow-pop)] flex flex-col`}
        >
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
  const eligTotal = [...eligCounts.values()].reduce((a, b) => a + b, 0);
  const [showVerdict, setShowVerdict] = useState(false);
  const toggleElig = (name: string) => update({ elig: (f.elig.includes(name) ? f.elig.filter((x) => x !== name) : [...f.elig, name]).join(",") });
  const toggleType = (t: string) => update({ type: (f.types.includes(t) ? f.types.filter((x) => x !== t) : [...f.types, t]).join(",") });
  const clearAll = () => update({
    elig: "", posted: "", type: "", remote: "", email: "", vendor: "", tech: "", role: "", wm: "", eng: "", level: "", unique: "",
    country: "", source: "", salary: "", location: "",
  });
  const signals = [f.applyEmail, f.vendor, f.hasSalary, f.tech].filter(Boolean).length;
  const countryName = (c: string) => (c === "unknown" ? "Not known" : c === "Multiple" ? "Several countries" : c);

  return (
    <section id="job-filters" aria-label="Filters" className="bg-white border border-line rounded-2xl shadow-[var(--shadow-card)] p-3 sm:p-4 flex flex-col gap-3">
      <div className="flex items-center gap-2">
        {/* always one line: when the filters do not fit, the line scrolls sideways (no visible scrollbar) */}
        <div className="flex-1 min-w-0 flex flex-nowrap items-center gap-1.5 overflow-x-auto overscroll-x-contain [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        <button
          type="button"
          aria-expanded={showVerdict}
          aria-controls="india-verdict"
          onClick={() => setShowVerdict((v) => !v)}
          className={`shrink-0 inline-flex items-center gap-1.5 h-9 pl-3 pr-2.5 rounded-full border text-[13px] font-semibold cursor-pointer whitespace-nowrap transition-colors ${
            showVerdict || f.elig.length ? "bg-brand-soft text-brand border-brand/40" : "bg-white text-body border-line hover:border-brand/40"
          }`}
        >
          <Icon name="globe" size={15} />
          India verdict
          {f.elig.length ? <span title={f.elig.join(", ")} className="min-w-5 h-5 px-1.5 rounded-full bg-brand text-white text-[11px] font-bold leading-5 text-center tnum">{f.elig.length}</span> : null}
          <Icon name="chevronDown" size={15} className={`transition-transform ${showVerdict ? "rotate-180" : ""}`} />
        </button>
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

        </div>
        {/* Clear all stays at the end of the same line, it never drops below the filters */}
        {activeCount ? (
          <button type="button" onClick={clearAll} title="Clear all filters" className="shrink-0 inline-flex items-center gap-1.5 h-9 px-3 rounded-full border border-line bg-white text-[13px] font-semibold text-brand cursor-pointer whitespace-nowrap hover:border-brand/40 hover:bg-brand-soft">
            <Icon name="close" size={14} />Clear ({activeCount})
          </button>
        ) : null}
      </div>

      {/* India delivery verdict tiles: folded away by default, opened with the "India verdict" button */}
      {showVerdict ? (
        <div className="flex flex-col lg:flex-row lg:items-center gap-3 lg:gap-4" id="india-verdict" role="group" aria-label="India delivery verdict">
          <div className="lg:w-[200px] shrink-0 flex items-center gap-2.5 lg:pr-4 lg:border-r lg:border-line">
            <span aria-hidden="true" className="w-10 h-10 shrink-0 rounded-xl bg-brand-soft text-brand-dark flex items-center justify-center"><Icon name="globe" size={20} strokeWidth={2.1} /></span>
            <span className="flex flex-col min-w-0">
              <span className="text-[14px] font-semibold text-ink">India Delivery Verdict</span>
              <span className="text-xs text-muted">Tap a tile to filter, again to clear</span>
            </span>
          </div>
          <div className="flex-1 grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-6 gap-2">
            {ELIGIBILITY_ORDER.map((e) => {
              const on = f.elig.includes(e);
              const v = VERDICT[e];
              const n = eligCounts.get(e);
              return (
                <button
                  key={e}
                  type="button"
                  aria-pressed={on}
                  onClick={() => toggleElig(e)}
                  className={`relative text-left rounded-xl px-3 py-2 border-0 cursor-pointer flex flex-col gap-0.5 min-w-0 transition-shadow ${v.tile} ${v.text} ${
                    on ? "ring-2 ring-current shadow-[var(--shadow-card-hover)]" : "hover:shadow-[var(--shadow-card-hover)]"
                  }`}
                >
                  <span className="flex items-center gap-1.5 text-[13px] font-semibold truncate">
                    <Icon name={v.icon} size={15} strokeWidth={2.1} />{e}
                    {on ? <Icon name="check" size={14} strokeWidth={2.6} className="ml-auto" /> : null}
                  </span>
                  <span className="text-[18px] font-bold tracking-[-0.02em] text-ink tnum">{n != null ? fmt(n) : "\u2014"}</span>
                  <span className="text-[11px] text-body">{eligTotal && n != null ? `${Math.round((n / eligTotal) * 100)}% of jobs` : "\u00A0"}</span>
                </button>
              );
            })}
          </div>
        </div>
      ) : null}
    </section>
  );
}