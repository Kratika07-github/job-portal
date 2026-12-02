import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { fetchTargets, type JobDetail } from "../../api";
import { label, formatDate, formatDateTime, formatSalaryLong, JOB_TYPE_LABELS, SENIORITY_LABELS, timeAgo, WORKPLACE_LABELS, ENGAGEMENT_LABELS, ROLE_FAMILY_LABELS } from "../../lib/format";
import ApplyEmailButton from "../ApplyEmails";
import ContactVendorButton from "../ContactVendor";
import Description from "../Description";
import EligibilityBlock from "../Eligibility";
import JobInsights from "../JobInsights";
import { Badge, ButtonLink, Card, CardHeader, Icon, KeyValue, LetterTile } from "../kit";
import SaveJobButton from "../SaveJobButton";
import { sourceName } from "../ui";

function experience(j: JobDetail): string | null {
  const i = j.insights;
  if (!i || (i.experience_min == null && i.experience_max == null)) return null;
  if (i.experience_min != null && i.experience_max != null && i.experience_min !== i.experience_max) return `${i.experience_min}–${i.experience_max} years`;
  return `${i.experience_min ?? i.experience_max}+ years`;
}

/** Facts that decide whether to pursue the job, in one strip. Missing values show "—", never a guess. */
function factItems(j: JobDetail) {
  const salary = formatSalaryLong(j.salary_min, j.salary_max, j.currency, j.salary_period);
  const i = j.insights;
  return [
    { k: "Pay", v: salary ?? i?.rate ?? "—" },
    { k: "Job type", v: j.job_type ? JOB_TYPE_LABELS[j.job_type] : label(ENGAGEMENT_LABELS, i?.engagement) || "—" },
    { k: "Work model", v: label(WORKPLACE_LABELS, j.workplace_type ?? i?.work_model) || "—" },
    { k: "Seniority", v: label(SENIORITY_LABELS, i?.seniority) || j.seniority || "—" },
    { k: "Experience", v: experience(j) ?? "—" },
    { k: "Openings", v: i?.positions ? String(i.positions) : "—" },
  ];
}

function CompanyCard({ company }: { company: string | null }) {
  const q = useQuery({
    queryKey: ["targets", { q: company }],
    queryFn: () => fetchTargets({ q: company ?? "" }),
    enabled: Boolean(company),
    staleTime: 5 * 60_000,
  });
  const t = q.data?.find((x) => x.name.toLowerCase() === (company ?? "").toLowerCase()) ?? null;
  return (
    <Card className="flex flex-col gap-4">
      <div className="flex items-center gap-3">
        <LetterTile name={company} size={44} />
        <div className="min-w-0">
          <div className="font-bold truncate">{company ?? "Company not given"}</div>
          <div className="text-xs text-muted">{t ? `${label({ end_client: "End client", staffing_vendor: "Staffing vendor", system_integrator: "System integrator", msp: "MSP" }, t.company_type) || "Target company"}${t.priority ? ` · ${t.priority}` : ""}` : "Not on the target list"}</div>
        </div>
      </div>
      {t ? (
        <>
          <dl className="m-0 grid grid-cols-3 gap-3 text-center">
            <div><dt className="text-xs text-muted">Open jobs</dt><dd className="m-0 text-lg font-bold tnum">{t.jobs_total}</dd></div>
            <div><dt className="text-xs text-muted">Last 7 days</dt><dd className="m-0 text-lg font-bold tnum">{t.jobs_7d}</dd></div>
            <div><dt className="text-xs text-muted">Contacts</dt><dd className="m-0 text-lg font-bold tnum">{t.contacts ?? 0}</dd></div>
          </dl>
          <ButtonLink to={`/companies/${t.id}`} variant="secondary" iconRight="arrowRight">Company intelligence</ButtonLink>
        </>
      ) : company ? (
        <ButtonLink to={`/jobs?q=${encodeURIComponent(company)}`} variant="secondary" icon="search">All jobs from this company</ButtonLink>
      ) : null}
    </Card>
  );
}

/** One job: used by the full page (/jobs/:id) and the Job Explorer side panel (compact). */
export default function JobView({ j, compact = false }: { j: JobDetail; compact?: boolean }) {
  const link = j.job_url || j.apply_url;
  const place = j.location_raw || j.countries_allowed;
  return (
    <article aria-labelledby={`job-${j.id}-title`} className="flex flex-col gap-4">
      <header className="rounded-2xl bg-forest text-white overflow-hidden">
        <div className={`flex flex-col gap-4 ${compact ? "p-5" : "p-6 sm:p-7"}`}>
          <div className="flex items-start gap-4">
            <span className="hidden sm:block"><LetterTile name={j.company} size={compact ? 44 : 56} dark={false} /></span>
            <div className="flex-1 min-w-0">
              <p className="m-0 text-sm font-semibold text-lime">{j.company ?? "Company not given"}{place ? <span className="text-on-forest font-medium"> · {place}</span> : null}</p>
              <h1 id={`job-${j.id}-title`} className={`m-0 mt-1 font-bold tracking-tight leading-tight ${compact ? "text-xl" : "text-[26px] sm:text-[30px]"}`}>{j.title ?? "(no title)"}</h1>
              <p className="m-0 mt-2 text-[13px] text-on-forest-muted">
                Posted {timeAgo(j.posted_at).toLowerCase()} · via {sourceName(j.source)} · last checked {timeAgo(j.last_seen_at).toLowerCase()}
              </p>
            </div>
            <SaveJobButton job={{ id: j.id, title: j.title, company: j.company, location: place, eligibility: j.eligibility ?? j.eligibility_detail?.label ?? null }} />
          </div>
          <div className="flex flex-wrap gap-2">
            {j.apply_url || j.job_url ? <ButtonLink href={(j.apply_url || j.job_url) as string} variant="lime" iconRight="external">Apply on site</ButtonLink> : null}
            <ApplyEmailButton emails={j.apply_emails} title={j.title} company={j.company} link={link} shape="rect" />
            <ContactVendorButton jobId={j.id} title={j.title} link={link} shape="rect" />
            {j.job_url && j.job_url !== j.apply_url ? <ButtonLink href={j.job_url} variant="ghost" className="!text-on-forest hover:!bg-forest-2" iconRight="external">Original posting</ButtonLink> : null}
          </div>
        </div>
        <dl className={`m-0 grid grid-cols-2 sm:grid-cols-3 ${compact ? "" : "lg:grid-cols-6"} gap-px bg-forest-3 border-t border-forest-3`}>
          {factItems(j).map((f) => (
            <div key={f.k} className="bg-forest-2 px-4 py-3 min-w-0">
              <dt className="text-xs text-on-forest-muted">{f.k}</dt>
              <dd className="m-0 mt-0.5 text-sm font-bold text-white break-words">{f.v}</dd>
            </div>
          ))}
        </dl>
      </header>

      <div className={compact ? "flex flex-col gap-4" : "grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_380px] gap-4 items-start"}>
        <div className="flex flex-col gap-4 min-w-0">
          {compact ? <EligibilityBlock e={j.eligibility_detail} jobId={j.id} /> : null}
          <JobInsights insights={j.insights} hasSalary={Boolean(j.salary_min || j.salary_max)} />
          <Card className="flex flex-col gap-3">
            <CardHeader title="Job description" />
            {j.description ? (
              <div className="text-[15px] leading-relaxed text-body whitespace-pre-line break-words"><Description text={j.description} source={j.source} /></div>
            ) : (
              <p className="m-0 text-sm text-muted">No description was given. Open the original posting for the details.</p>
            )}
          </Card>
        </div>
        {compact ? (
          <Link to={`/jobs/${j.id}`} className="self-start inline-flex items-center gap-1.5 min-h-11 text-sm font-semibold text-brand no-underline hover:underline">
            Open as a full page <Icon name="arrowRight" size={15} />
          </Link>
        ) : (
          <aside className="flex flex-col gap-4 min-w-0">
            <EligibilityBlock e={j.eligibility_detail} jobId={j.id} />
            <CompanyCard company={j.company} />
            <Card className="flex flex-col gap-3">
              <CardHeader title="Listing details" subtitle="As the source gave them" />
              <KeyValue cols={2} items={[
                { k: "Location (as given)", v: j.location_raw || "—" },
                { k: "Countries allowed", v: j.countries_allowed || "—" },
                { k: "Timezones", v: j.timezones || "—" },
                { k: "Role family", v: label(ROLE_FAMILY_LABELS, j.intel?.role_family ?? j.insights?.role_family) || "—" },
                { k: "Posted", v: formatDate(j.posted_at) },
                { k: "First seen", v: formatDateTime(j.first_seen_at) },
              ]} />
              {j.tags ? (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {j.tags.split(/[,;|]/).map((t) => t.trim()).filter((t, i, all) => t && t.length < 40 && all.indexOf(t) === i).slice(0, 15).map((t) => <Badge key={t}>{t}</Badge>)}
                </div>
              ) : null}
            </Card>
          </aside>
        )}
      </div>
    </article>
  );
}
