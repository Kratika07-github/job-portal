import { Link } from "react-router-dom";

import type { JobSummary } from "../../api";
import { ENGAGEMENT_LABELS, formatSalary, JOB_TYPE_LABELS, label, locationText, ROLE_FAMILY_LABELS, SENIORITY_LABELS, timeAgo, WORKPLACE_LABELS } from "../../lib/format";
import { EligibilityBadge } from "../Eligibility";
import { Badge, Icon, tdCls, thCls } from "../kit";
import SaveJobButton from "../SaveJobButton";
import CompanyMark from "../CompanyMark";

const pay = (j: JobSummary) => {
  const s = formatSalary(j.salary_min, j.salary_max, j.currency, j.salary_period);
  return s !== "—" ? s : j.intel?.rate ?? null;
};
const terms = (j: JobSummary) => (j.job_type ? JOB_TYPE_LABELS[j.job_type] : label(ENGAGEMENT_LABELS, j.intel?.engagement) || null);
const work = (j: JobSummary) => label(WORKPLACE_LABELS, j.workplace_type ?? j.intel?.work_model) || null;
const saveable = (j: JobSummary) => ({ id: j.id, title: j.title, company: j.company, location: locationText(j.location_raw, j.countries_allowed), eligibility: j.eligibility ?? null });

function Signals({ j }: { j: JobSummary }) {
  return (
    <span className="inline-flex items-center gap-3 text-xs text-muted">
      {j.has_apply_email ? <span className="inline-flex items-center gap-1" title="The post gives an e-mail to apply"><Icon name="mail" size={14} />Email</span> : null}
      {j.has_vendor_contact ? <span className="inline-flex items-center gap-1" title="Company is in our contact sheet"><Icon name="user" size={14} />Contacts</span> : null}
      {j.intel?.duplicates ? <span title="Same opening posted elsewhere">+{j.intel.duplicates} posting{j.intel.duplicates > 1 ? "s" : ""}</span> : null}
    </span>
  );
}

/** Card for the 3-column grid. The whole card opens the job; the save button sits above the link. */
export function JobCard({ j }: { j: JobSummary }) {
  const p = pay(j);
  return (
    <article className="relative group bg-white border border-line rounded-2xl p-5 flex flex-col gap-3.5 shadow-[var(--shadow-card)] hover:border-brand hover:shadow-[var(--shadow-pop)] transition-shadow">
      <div className="flex items-start gap-3">
        <CompanyMark name={j.company} size={42} />
        <div className="flex-1 min-w-0">
          <div className="text-sm font-semibold truncate">{j.company ?? "Company not given"}</div>
          <div className="text-xs text-muted truncate">{locationText(j.location_raw, j.countries_allowed)}</div>
        </div>
        <span className="relative z-10"><SaveJobButton job={saveable(j)} size="sm" /></span>
      </div>
      <h3 className="m-0 text-[16px] font-bold leading-snug tracking-tight min-h-[44px]">
        <Link to={`/jobs/${j.id}`} className="text-ink no-underline after:absolute after:inset-0 after:rounded-2xl group-hover:text-brand">
          {j.title ?? "(no title)"}
        </Link>
      </h3>
      <div className="flex flex-wrap gap-1.5">
        <EligibilityBadge label={j.eligibility} />
        {terms(j) ? <Badge>{terms(j)}</Badge> : null}
        {work(j) ? <Badge>{work(j)}</Badge> : null}
        {j.intel?.seniority ? <Badge>{label(SENIORITY_LABELS, j.intel.seniority)}</Badge> : null}
        {j.intel?.restricted ? <Badge tone="danger">Restriction in post</Badge> : null}
      </div>
      <div className="mt-auto pt-3 border-t border-line-soft flex items-center justify-between gap-2">
        <span className={`text-[15px] font-bold tnum ${p ? "text-ink" : "text-muted font-medium text-[13px]"}`}>{p ?? "Pay not given"}</span>
        <span className="text-xs text-muted">{timeAgo(j.posted_at)}</span>
      </div>
      <Signals j={j} />
    </article>
  );
}

/** Dense table for scanning many jobs. */
export function JobTable({ items }: { items: JobSummary[] }) {
  return (
    <div className="bg-white border border-line rounded-2xl shadow-[var(--shadow-card)] relative overflow-x-auto">
      <table className="w-full min-w-[1040px] border-collapse text-sm">
        <thead>
          <tr>
            <th scope="col" className={thCls}>Role</th>
            <th scope="col" className={thCls}>India</th>
            <th scope="col" className={thCls}>Terms</th>
            <th scope="col" className={thCls}>Work model</th>
            <th scope="col" className={thCls}>Location</th>
            <th scope="col" className={`${thCls} text-right`}>Pay</th>
            <th scope="col" className={thCls}>Signals</th>
            <th scope="col" className={`${thCls} text-right`}>Posted</th>
            <th scope="col" className={thCls}><span className="sr-only">Save</span></th>
          </tr>
        </thead>
        <tbody>
          {items.map((j) => (
            <tr key={j.id} className="hover:bg-hover">
              <td className={tdCls}>
                <Link to={`/jobs/${j.id}`} className="font-semibold text-ink no-underline hover:text-brand">{j.title ?? "(no title)"}</Link>
                <div className="text-xs text-muted">{j.company ?? "Company not given"}{j.intel?.role_family ? ` · ${label(ROLE_FAMILY_LABELS, j.intel.role_family)}` : ""}</div>
              </td>
              <td className={tdCls}><EligibilityBadge label={j.eligibility} /></td>
              <td className={`${tdCls} whitespace-nowrap`}>{terms(j) ?? "—"}</td>
              <td className={tdCls}>{work(j) ?? "—"}</td>
              <td className={`${tdCls} max-w-[200px] truncate`} title={locationText(j.location_raw, j.countries_allowed)}>{locationText(j.location_raw, j.countries_allowed)}</td>
              <td className={`${tdCls} text-right tnum whitespace-nowrap font-semibold`}>{pay(j) ?? <span className="text-muted font-normal">—</span>}</td>
              <td className={tdCls}><Signals j={j} /></td>
              <td className={`${tdCls} text-right text-muted whitespace-nowrap`}>{timeAgo(j.posted_at)}</td>
              <td className={`${tdCls} w-12`}><SaveJobButton job={saveable(j)} size="sm" /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Compact row for the split view (list + detail panel). Clicking selects; ctrl/cmd-click opens the full page. */
export function JobRow({ j, active, onSelect }: { j: JobSummary; active: boolean; onSelect: (e: React.MouseEvent) => void }) {
  const p = pay(j);
  return (
    <Link
      to={`/jobs/${j.id}`}
      aria-current={active ? "true" : undefined}
      onClick={onSelect}
      className={`block no-underline bg-white rounded-2xl p-4 border text-ink ${active ? "border-brand ring-2 ring-brand/20" : "border-line hover:border-brand"}`}
    >
      <span className="flex items-start gap-3">
        <CompanyMark name={j.company} size={36} />
        <span className="flex-1 min-w-0">
          <span className="block font-bold text-[15px] leading-snug">{j.title ?? "(no title)"}</span>
          <span className="block mt-0.5 text-[13px] text-muted truncate">{j.company ?? "Company not given"} · {locationText(j.location_raw, j.countries_allowed)}</span>
        </span>
        <span className="text-xs text-muted whitespace-nowrap">{timeAgo(j.posted_at)}</span>
      </span>
      <span className="flex flex-wrap items-center gap-1.5 mt-3">
        <EligibilityBadge label={j.eligibility} />
        {terms(j) ? <Badge>{terms(j)}</Badge> : null}
        {work(j) ? <Badge>{work(j)}</Badge> : null}
        {p ? <Badge tone="success">{p}</Badge> : null}
      </span>
    </Link>
  );
}
