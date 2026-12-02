import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { fetchJob } from "../api";
import ApplyEmailButton from "../components/ApplyEmails";
import ContactVendorButton from "../components/ContactVendor";
import Description from "../components/Description";
import EligibilityBlock from "../components/Eligibility";
import JobInsights from "../components/JobInsights";
import { Card, Chip, ErrorBox, Loading, SectionTitle } from "../components/ui";
import { formatDate, formatDateTime, formatSalaryLong, JOB_TYPE_LABELS } from "../lib/format";

function Fact({ label, value }: { label: string; value: string | null | undefined }) {
  return (
    <div className="flex flex-col gap-1">
      <dt className="text-muted text-xs font-semibold uppercase tracking-wide">{label}</dt>
      <dd className="m-0 text-sm">{value || "—"}</dd>
    </div>
  );
}

const WORKPLACE: Record<string, string> = { remote: "Remote", hybrid: "Hybrid", onsite: "On-site" };

export default function JobDetailPage() {
  const { id = "" } = useParams();
  const job = useQuery({ queryKey: ["job", id], queryFn: () => fetchJob(id), enabled: Boolean(id) });
  const j = job.data;

  return (
    <>
      <Link to="/jobs" className="inline-flex items-center gap-1.5 min-h-11 text-sm font-medium text-brand no-underline self-start">
        <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M15 18l-6-6 6-6" />
        </svg>
        Back to jobs
      </Link>

      {job.isLoading ? <Loading /> : null}
      {job.isError ? <ErrorBox error={job.error} /> : null}

      {j ? (
        <>
          <header className="bg-white border border-line rounded-xl p-6 flex flex-wrap justify-between items-start gap-5">
            <div className="flex-[1_1_420px] flex flex-col gap-2.5">
              <h1 className="m-0 font-display text-[28px] font-semibold tracking-tight">{j.title ?? "(no title)"}</h1>
              <p className="m-0 text-base text-body">{j.company ?? "Company not given"}</p>
              <div className="flex flex-wrap gap-2">
                {j.job_type ? <Chip tone="brand">{JOB_TYPE_LABELS[j.job_type]}</Chip> : null}
                {j.employment_type ? <Chip>{j.employment_type}</Chip> : null}
                {j.seniority ? <Chip>{j.seniority}</Chip> : null}
              </div>
            </div>
            <div className="flex flex-wrap gap-2.5">
              {j.job_url ? (
                <a href={j.job_url} target="_blank" rel="noreferrer" className="inline-flex items-center min-h-11 px-4 border border-[#D0D5DD] rounded-lg bg-white text-body text-sm font-semibold no-underline">
                  View original posting
                </a>
              ) : null}
              <ApplyEmailButton emails={j.apply_emails} title={j.title} company={j.company} link={j.job_url || j.apply_url} shape="rect" />
              <ContactVendorButton jobId={j.id} title={j.title} link={j.job_url || j.apply_url} shape="rect" />
              {j.apply_url ? (
                <a href={j.apply_url} target="_blank" rel="noreferrer" className="inline-flex items-center min-h-11 px-4 rounded-lg bg-brand text-white text-sm font-semibold no-underline">
                  Open apply link
                </a>
              ) : null}
            </div>
          </header>

          <EligibilityBlock e={j.eligibility_detail} jobId={j.id} roleFamily={j.insights?.role_family} />

          <JobInsights insights={j.insights} hasSalary={Boolean(j.salary_min || j.salary_max)} />

          <div className="flex flex-wrap gap-5 items-start">
            <Card className="flex-[2_1_480px] min-w-0 flex flex-col gap-3.5">
              <SectionTitle>Job description</SectionTitle>
              {j.description ? (
                <div className="text-[15px] leading-relaxed text-body whitespace-pre-line break-words"><Description text={j.description} source={j.source} /></div>
              ) : (
                <p className="m-0 text-sm text-muted">No description was given. Open the original posting for the details.</p>
              )}
            </Card>

            <aside className="flex-[1_1_280px] min-w-0 flex flex-col gap-5">
              <Card className="flex flex-col gap-4">
                <SectionTitle>Job facts</SectionTitle>
                <dl className="m-0 grid grid-cols-1 gap-3.5">
                  <Fact label="Location (as given)" value={j.location_raw} />
                  <Fact label="Workplace" value={j.workplace_type ? WORKPLACE[j.workplace_type] : null} />
                  <Fact label="Countries allowed" value={j.countries_allowed} />
                  <Fact label="Timezones" value={j.timezones} />
                  <Fact label="Salary" value={formatSalaryLong(j.salary_min, j.salary_max, j.currency, j.salary_period)} />
                  <Fact label="Tags" value={j.tags} />
                  <Fact label="Posted" value={formatDate(j.posted_at)} />
                  <Fact label="First seen" value={formatDateTime(j.first_seen_at)} />
                  <Fact label="Last seen" value={formatDateTime(j.last_seen_at)} />
                </dl>
              </Card>

              {j.eligibility_detail ? null : (
                <section aria-labelledby="eligibility" className="bg-white border border-dashed border-[#D0D5DD] rounded-xl p-6 flex flex-col gap-2">
                  <h2 id="eligibility" className="m-0 font-display text-base font-semibold">India eligibility</h2>
                  <p className="m-0 text-sm leading-normal text-muted">Not checked yet. New jobs are checked after each fetch.</p>
                </section>
              )}
            </aside>
          </div>
        </>
      ) : null}
    </>
  );
}
