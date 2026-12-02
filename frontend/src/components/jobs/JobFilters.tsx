import type { ReactNode } from "react";

import type { IntelFacets, NameCount } from "../../api";
import { ENGAGEMENT_LABELS, JOB_TYPE_LABELS, label, ROLE_FAMILY_LABELS, SENIORITY_LABELS, WORKPLACE_LABELS } from "../../lib/format";
import { ELIGIBILITY_COLOR, ELIGIBILITY_ORDER } from "../../lib/labels";
import { Button, Icon, inputCls, selectCls } from "../kit";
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

function Group({ title, children, hint }: { title: string; children: ReactNode; hint?: string }) {
  return (
    <div className="py-4 border-t border-line-soft first:border-t-0 first:pt-0">
      <fieldset className="m-0 p-0 border-0 min-w-0 flex flex-col gap-1.5">
        <legend className="p-0 mb-2 text-xs font-bold uppercase tracking-[0.06em] text-muted">{title}</legend>
        {hint ? <p className="m-0 -mt-1 mb-1 text-xs text-muted">{hint}</p> : null}
        {children}
      </fieldset>
    </div>
  );
}

function Check({ checked, onChange, children, count, swatch }: { checked: boolean; onChange: (v: boolean) => void; children: ReactNode; count?: number; swatch?: string }) {
  return (
    <label className="flex items-center gap-2.5 min-h-9 px-1 -mx-1 rounded-lg text-sm text-body cursor-pointer hover:bg-hover">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="w-[18px] h-[18px] accent-[var(--color-brand)]" />
      {swatch ? <span aria-hidden="true" className="w-2.5 h-2.5 rounded-[3px]" style={{ background: swatch }} /> : null}
      <span className="flex-1">{children}</span>
      {count != null ? <span className="text-xs text-muted tnum">{count.toLocaleString()}</span> : null}
    </label>
  );
}

function Radio({ name, value, current, onChange, children }: { name: string; value: string; current: string; onChange: (v: string) => void; children: ReactNode }) {
  return (
    <label className="flex items-center gap-2.5 min-h-9 px-1 -mx-1 rounded-lg text-sm text-body cursor-pointer hover:bg-hover">
      <input type="radio" name={name} checked={current === value} onChange={() => onChange(value)} className="w-[18px] h-[18px] accent-[var(--color-brand)]" />
      {children}
    </label>
  );
}

function FacetSelect({ id, label: text, value, options, labels, all, onChange }: {
  id: string; label: string; value: string; options: NameCount[]; labels: Record<string, string>; all: string; onChange: (v: string) => void;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-[13px] font-semibold text-body">{text}</label>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)} className={`${selectCls} ${value ? "border-brand font-semibold" : ""}`}>
        <option value="">{all}</option>
        {options.map((o) => <option key={o.name} value={o.name}>{label(labels, o.name)} ({o.count.toLocaleString()})</option>)}
      </select>
    </div>
  );
}

export default function JobFilters({ f, update, facets, countries, typeCount, locInput, setLocInput, onClose, activeCount }: {
  f: JobFilterState;
  update: (changes: Record<string, string>) => void;
  facets: IntelFacets | undefined;
  countries: NameCount[] | undefined;
  typeCount: (t: string) => number | undefined;
  locInput: string;
  setLocInput: (v: string) => void;
  onClose: () => void;
  activeCount: number;
}) {
  const eligCounts = new Map((facets?.eligibility ?? []).map((e) => [e.name, e.count]));
  const toggleElig = (name: string, on: boolean) => update({ elig: (on ? [...f.elig, name] : f.elig.filter((x) => x !== name)).join(",") });
  const toggleType = (t: string, on: boolean) => update({ type: (on ? [...f.types, t] : f.types.filter((x) => x !== t)).join(",") });
  const clearAll = () => update({
    elig: "", posted: "", type: "", remote: "", email: "", vendor: "", tech: "", role: "", wm: "", eng: "", level: "", unique: "",
    country: "", source: "", salary: "", location: "",
  });

  return (
    <aside id="job-filters" aria-label="Filters" className="bg-white border border-line rounded-2xl shadow-[var(--shadow-card)] flex flex-col">
      <div className="flex items-center justify-between gap-2 px-5 py-4 border-b border-line">
        <h2 className="m-0 text-[15px] font-bold flex items-center gap-2"><Icon name="filter" size={16} />Filters{activeCount ? <span className="px-1.5 rounded-md bg-forest text-lime text-xs tnum">{activeCount}</span> : null}</h2>
        <div className="flex items-center gap-1">
          {activeCount ? <Button size="sm" variant="ghost" onClick={clearAll}>Clear all</Button> : null}
          <button type="button" aria-label="Close filters" onClick={onClose} className="w-9 h-9 rounded-lg border border-line bg-white text-body flex items-center justify-center cursor-pointer hover:bg-hover">
            <Icon name="close" size={16} />
          </button>
        </div>
      </div>
      <div className="px-5 py-4 flex flex-col">
        {facets?.eligibility?.length ? (
          <Group title="India eligibility" hint="Can we deliver it from India?">
            {ELIGIBILITY_ORDER.filter((e) => eligCounts.has(e)).map((e) => (
              <Check key={e} checked={f.elig.includes(e)} onChange={(on) => toggleElig(e, on)} count={eligCounts.get(e)} swatch={ELIGIBILITY_COLOR[e]}>{e}</Check>
            ))}
          </Group>
        ) : null}

        <Group title="Posted">
          {POSTED.map((p) => <Radio key={p.value} name="posted" value={p.value} current={f.posted} onChange={(v) => update({ posted: v })}>{p.label}</Radio>)}
        </Group>

        <Group title="Job type" hint="From the listing">
          {JOB_TYPES.map((t) => <Check key={t} checked={f.types.includes(t)} onChange={(on) => toggleType(t, on)} count={typeCount(t)}>{JOB_TYPE_LABELS[t]}</Check>)}
        </Group>

        <Group title="Work model">
          <Check checked={f.remote} onChange={(on) => update({ remote: on ? "1" : "" })} count={typeCount("remote")}>Listing marked remote</Check>
          {facets ? (
            <FacetSelect id="f-wm" label="From the post (AI)" value={f.wm} options={facets.work_model} labels={WORKPLACE_LABELS} all="Any" onChange={(v) => update({ wm: v })} />
          ) : null}
        </Group>

        {facets ? (
          <Group title="Role & terms">
            <div className="flex flex-col gap-3">
              <Check checked={f.tech} onChange={(on) => update({ tech: on ? "1" : "" })} count={facets.tech}>Tech roles only</Check>
              <FacetSelect id="f-role" label="Role family" value={f.role} options={facets.role_family} labels={ROLE_FAMILY_LABELS} all="All roles" onChange={(v) => update({ role: v })} />
              <FacetSelect id="f-level" label="Seniority" value={f.level} options={facets.seniority} labels={SENIORITY_LABELS} all="Any level" onChange={(v) => update({ level: v })} />
              <FacetSelect id="f-eng" label="Engagement (from the post)" value={f.eng} options={facets.engagement} labels={ENGAGEMENT_LABELS} all="Any" onChange={(v) => update({ eng: v })} />
            </div>
          </Group>
        ) : null}

        <Group title="Location">
          <div className="flex flex-col gap-3">
            <div className="flex flex-col gap-1.5">
              <label htmlFor="f-loc" className="text-[13px] font-semibold text-body">Location contains</label>
              <input id="f-loc" type="search" value={locInput} onChange={(e) => setLocInput(e.target.value)} placeholder="Texas, Bengaluru, Remote" className={inputCls} />
            </div>
            <div className="flex flex-col gap-1.5">
              <label htmlFor="f-country" className="text-[13px] font-semibold text-body">Country</label>
              <select id="f-country" value={f.country} onChange={(e) => update({ country: e.target.value })} className={`${selectCls} ${f.country ? "border-brand font-semibold" : ""}`}>
                <option value="">All countries</option>
                {(countries ?? []).map((c) => (
                  <option key={c.name} value={c.name}>
                    {c.name === "unknown" ? "Not known" : c.name === "Multiple" ? "Several countries" : c.name} ({c.count.toLocaleString()})
                  </option>
                ))}
              </select>
            </div>
          </div>
        </Group>

        <Group title="Signals">
          <Check checked={f.applyEmail} onChange={(on) => update({ email: on ? "1" : "" })}>Recruiter email in the post</Check>
          <Check checked={f.vendor} onChange={(on) => update({ vendor: on ? "1" : "" })}>Company in our contact sheet</Check>
          <Check checked={f.hasSalary} onChange={(on) => update({ salary: on ? "1" : "" })}>Salary given</Check>
          <Check checked={f.unique} onChange={(on) => update({ unique: on ? "1" : "" })}>One posting per opening</Check>
        </Group>

        <Group title="Source">
          <label htmlFor="f-source" className="sr-only">Source</label>
          <select id="f-source" value={f.source} onChange={(e) => update({ source: e.target.value })} className={`${selectCls} ${f.source ? "border-brand font-semibold" : ""}`}>
            <option value="">All sources</option>
            {Object.entries(SOURCE_NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </Group>
      </div>
    </aside>
  );
}
