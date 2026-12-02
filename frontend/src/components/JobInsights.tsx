import { useState } from "react";

import type { JobInsights as Insights, LabelledLine } from "../api";
import { ENGAGEMENT_LABELS, label, ROLE_FAMILY_LABELS, SENIORITY_LABELS, WORKPLACE_LABELS } from "../lib/format";

/**
 * Agent 2's reading of the post (K3): what kind of job it is, skills, rate, restrictions and other postings of the
 * same opening. Every value can show the line of the post it came from ("why?"), so a wrong reading is easy to see.
 */

function Why({ text }: { text: string | null | undefined }) {
  const [open, setOpen] = useState(false);
  if (!text) return null;
  return (
    <span className="inline-flex flex-col">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="self-start text-xs font-semibold text-brand bg-transparent border-0 p-0 min-h-6 cursor-pointer"
      >
        {open ? "hide" : "why?"}
      </button>
      {open ? <q className="mt-0.5 block text-[13px] leading-snug text-muted pl-3 border-l-2 border-line-strong">{text.length > 240 ? `${text.slice(0, 240)}…` : text}</q> : null}
    </span>
  );
}

function Row({ name, value, why }: { name: string; value: string | null | undefined; why?: string | null }) {
  if (!value) return null;
  return (
    <div className="flex flex-col gap-0.5 min-w-[140px]">
      <dt className="text-xs font-semibold text-muted">{name}</dt>
      <dd className="m-0 text-sm font-bold text-ink flex items-baseline gap-2 flex-wrap">
        {value}
        <Why text={why} />
      </dd>
    </div>
  );
}

function Lines({ title, items, tone }: { title: string; items: LabelledLine[]; tone: "warn" | "good" }) {
  if (!items.length) return null;
  const cls = tone === "warn" ? "bg-danger-soft text-danger" : "bg-success-soft text-success";
  return (
    <div className="flex flex-col gap-1.5">
      <h4 className="m-0 text-xs font-bold uppercase tracking-wide text-muted">{title}</h4>
      <ul className="m-0 p-0 list-none flex flex-col gap-1">
        {items.map((r) => (
          <li key={r.key} className="flex flex-wrap items-baseline gap-2">
            <span className={`px-2 py-0.5 rounded-md text-xs font-semibold ${cls}`}>{r.label}</span>
            <Why text={r.evidence} />
          </li>
        ))}
      </ul>
    </div>
  );
}

function experience(i: Insights): string | null {
  if (i.experience_min == null && i.experience_max == null) return null;
  if (i.experience_max != null && i.experience_min != null && i.experience_max !== i.experience_min)
    return `${i.experience_min}–${i.experience_max} years`;
  return `${i.experience_min ?? i.experience_max}+ years`;
}

export default function JobInsights({ insights: i, hasSalary }: { insights: Insights | null | undefined; hasSalary: boolean }) {
  if (!i) return null;
  const skills = [...i.skills_mandatory.map((s) => ({ s, must: true })), ...i.skills_preferred.map((s) => ({ s, must: false }))];
  return (
    <section aria-labelledby="insights-title" className="bg-white border border-line rounded-2xl shadow-[var(--shadow-card)] p-5 sm:p-6 flex flex-col gap-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="insights-title" className="m-0 text-base font-bold">AI job insights</h2>
        <span className="text-xs text-muted">Read from the post by our rules. Tap "why?" to see the line.</span>
      </div>

      <dl className="m-0 grid grid-cols-2 md:grid-cols-3 gap-x-6 gap-y-4">
        <Row name="Role" value={i.is_tech === false ? "Not a tech role" : label(ROLE_FAMILY_LABELS, i.role_family) || null} />
        <Row name="Level" value={label(SENIORITY_LABELS, i.seniority) || null} why={i.seniority_evidence} />
        <Row name="Work model" value={label(WORKPLACE_LABELS, i.work_model) || null} why={i.work_model_evidence} />
        <Row name="Engagement" value={label(ENGAGEMENT_LABELS, i.engagement) || null} why={i.engagement_evidence} />
        <Row name="Experience" value={experience(i)} />
        <Row name="Duration" value={i.duration} />
        <Row name="Openings" value={i.positions ? String(i.positions) : null} />
        {!hasSalary ? <Row name="Rate (from the post)" value={i.rate} why={i.rate_evidence} /> : null}
        <Row name="Location limit" value={i.countries.length ? i.countries.join(", ") : null} />
      </dl>

      {skills.length || i.certifications.length ? (
        <div className="flex flex-col gap-1.5">
          <h4 className="m-0 text-xs font-bold uppercase tracking-wide text-muted flex flex-wrap items-center gap-x-3 gap-y-1">Skills<span className="inline-flex items-center gap-1.5 normal-case tracking-normal font-semibold text-body"><span aria-hidden="true" className="w-3 h-3 rounded-[4px] bg-forest" />Required</span><span className="inline-flex items-center gap-1.5 normal-case tracking-normal font-semibold text-body"><span aria-hidden="true" className="w-3 h-3 rounded-[4px] bg-line-soft border border-line-strong" />Nice to have</span></h4>
          <div className="flex flex-wrap gap-1.5">
            {skills.map(({ s, must }) => (
              <span
                key={`${s}-${must}`}
                className={`px-2.5 py-1 rounded-lg text-xs font-semibold ${must ? "bg-forest text-white" : "bg-[#F0ECE6] text-body"}`}
              >
                {s}
              </span>
            ))}
            {i.certifications.map((c) => (
              <span key={c} className="px-2.5 py-1 rounded-lg text-xs font-semibold bg-warning-soft text-warning">Certification: {c}</span>
            ))}
          </div>
        </div>
      ) : null}

      <Lines title="Restrictions in the post" items={i.restrictions} tone="warn" />
      <Lines title="Open to" items={i.open_to} tone="good" />

      {i.duplicates.length ? (
        <div className="flex flex-col gap-1.5">
          <h4 className="m-0 text-xs font-bold uppercase tracking-wide text-muted">Same opening, also posted on</h4>
          <ul className="m-0 p-0 list-none flex flex-col gap-1">
            {i.duplicates.map((d) => (
              <li key={d.id} className="text-sm">
                {d.url ? (
                  <a href={d.url} target="_blank" rel="noreferrer" className="text-brand font-medium no-underline hover:underline">
                    {d.source}
                  </a>
                ) : (
                  <span className="font-medium">{d.source}</span>
                )}
                <span className="text-muted"> · {d.title}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}
