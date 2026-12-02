import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { fetchJob } from "../api";
import ApplyEmailButton from "./ApplyEmails";
import ContactVendorButton from "./ContactVendor";
import Description from "./Description";
import EligibilityBlock from "./Eligibility";
import JobInsights from "./JobInsights";
import { Chip, ErrorBox, Loading } from "./ui";
import { formatSalaryLong, JOB_TYPE_LABELS, timeAgo, WORKPLACE_LABELS } from "../lib/format";

/** The right-hand detail of the Jobs page: one job, with apply link and description. */
export default function JobPanel({ id }: { id: number }) {
  const job = useQuery({ queryKey: ["job", String(id)], queryFn: () => fetchJob(id) });
  const j = job.data;

  if (job.isLoading) {
    return (
      <div className="bg-white border border-line rounded-xl p-6">
        <Loading label="Loading job…" />
      </div>
    );
  }
  if (job.isError) return <ErrorBox error={job.error} />;
  if (!j) return null;

  const salary = formatSalaryLong(j.salary_min, j.salary_max, j.currency, j.salary_period);
  const skills = (j.tags ?? "")
    .split(/[,;|]/)
    .map((t) => t.trim())
    .filter((t, i, all) => t && t.length < 40 && all.indexOf(t) === i)
    .slice(0, 15);
  const place = j.location_raw || j.countries_allowed;

  return (
    <article aria-labelledby="job-panel-title" className="flex flex-col gap-4">
      <header className="bg-white border border-line rounded-xl p-6 flex flex-col gap-3">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <h2 id="job-panel-title" className="m-0 flex-[1_1_280px] font-display text-[22px] leading-snug font-semibold tracking-tight">
            {j.title ?? "(no title)"}
          </h2>
          <div className="flex flex-wrap gap-2">
            {j.job_url && j.job_url !== j.apply_url ? (
              <a
                href={j.job_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center min-h-11 px-4 border border-[#D0D5DD] rounded-full bg-white text-body text-sm font-semibold no-underline"
              >
                Original posting
              </a>
            ) : null}
            <ApplyEmailButton emails={j.apply_emails} title={j.title} company={j.company} link={j.job_url || j.apply_url} />
            <ContactVendorButton jobId={j.id} title={j.title} link={j.job_url || j.apply_url} />
            {j.apply_url || j.job_url ? (
              <a
                href={(j.apply_url || j.job_url) as string}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center min-h-11 px-5 rounded-full bg-brand text-white text-sm font-semibold no-underline hover:bg-brand-dark"
              >
                Apply now
              </a>
            ) : null}
          </div>
        </div>
        <p className="m-0 text-[15px] font-medium text-brand">{j.company ?? "Company not given"}</p>
        <p className="m-0 text-sm text-muted">
          {place ? `${place} · ` : ""}Posted {timeAgo(j.posted_at).toLowerCase()} · Last checked {timeAgo(j.last_seen_at).toLowerCase()}
        </p>
        <div className="flex flex-wrap gap-2">
          {j.job_type ? <Chip>{JOB_TYPE_LABELS[j.job_type]}</Chip> : null}
          {j.workplace_type ? <Chip>{WORKPLACE_LABELS[j.workplace_type]}</Chip> : null}
          {j.seniority ? <Chip>{j.seniority}</Chip> : null}
          {salary ? <Chip>{salary}</Chip> : null}
        </div>
      </header>

      <EligibilityBlock e={j.eligibility_detail} jobId={j.id} roleFamily={j.insights?.role_family} />

      <JobInsights insights={j.insights} hasSalary={Boolean(j.salary_min || j.salary_max)} />

      <section aria-label="Job details" className="bg-white border border-line rounded-xl p-6 flex flex-col gap-5">
        {skills.length ? (
          <div className="flex flex-col gap-2.5">
            <h3 className="m-0 text-base font-semibold">Skills and tags</h3>
            <div className="flex flex-wrap gap-2">
              {skills.map((s) => (
                <Chip key={s}>{s}</Chip>
              ))}
            </div>
          </div>
        ) : null}
        <div className="flex flex-col gap-2.5">
          <h3 className="m-0 text-base font-semibold">Description</h3>
          {j.description ? (
            <div className="text-[15px] leading-relaxed text-body whitespace-pre-line break-words"><Description text={j.description} source={j.source} /></div>
          ) : (
            <p className="m-0 text-sm text-muted">No description was given. Open the original posting for the details.</p>
          )}
        </div>
        <Link to={`/jobs/${j.id}`} className="self-start inline-flex items-center min-h-11 text-sm font-medium text-brand no-underline">
          Open as a full page
        </Link>
      </section>
    </article>
  );
}
