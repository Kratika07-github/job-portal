import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { fetchJobs, fetchTargetContacts, fetchTargets } from "../api";
import { ButtonLink, EmptyState, ErrorState, Icon, LoadingRows } from "../components/kit";
import { locationText, timeAgo } from "../lib/format";
import { initials } from "./Profile";
import { priorityPill } from "../lib/labels";

/* A recruiter (a person in the vendor contact sheet): who they are, how to reach them, and their company's open jobs. */

const DOT = " \u00B7 ";

function Channel({ href, icon, label, value }: { href: string; icon: "mail" | "phone" | "external"; label: string; value: string }) {
  return (
    <a href={href} target={href.startsWith("http") ? "_blank" : undefined} rel="noreferrer"
      className="flex items-center gap-3 p-3.5 rounded-2xl border border-line no-underline text-ink hover:border-brand hover:bg-hover min-w-0">
      <span aria-hidden="true" className="w-10 h-10 shrink-0 rounded-full bg-brand-soft text-brand flex items-center justify-center"><Icon name={icon} size={17} /></span>
      <span className="flex-1 min-w-0 flex flex-col">
        <span className="text-xs text-muted">{label}</span>
        <span className="text-sm font-semibold truncate">{value}</span>
      </span>
    </a>
  );
}

export default function RecruiterProfile() {
  const { targetId, contactId } = useParams();
  const tid = Number(targetId);
  const cid = Number(contactId);
  const people = useQuery({ queryKey: ["target-contacts", tid], queryFn: () => fetchTargetContacts(tid), enabled: !!tid, staleTime: 5 * 60_000 });
  const targets = useQuery({ queryKey: ["targets", {}], queryFn: () => fetchTargets({}), staleTime: 5 * 60_000 });
  const c = people.data?.find((p) => p.id === cid);
  const company = targets.data?.find((t) => t.id === tid);
  const jobs = useQuery({
    queryKey: ["jobs", "recruiter-company", company?.name],
    queryFn: () => fetchJobs({ q: company!.name, page: 1, pageSize: 6 }),
    enabled: !!company?.name,
  });
  const colleagues = (people.data ?? []).filter((p) => p.id !== cid).slice(0, 6);

  if (people.isLoading) return <div className="bg-white border border-line rounded-[20px] p-6"><LoadingRows rows={6} /></div>;
  if (people.isError) return <ErrorState error={people.error} onRetry={() => people.refetch()} />;
  if (!c) {
    return (
      <div className="bg-white border border-line rounded-[20px]">
        <EmptyState icon="user" title="Recruiter not found" action={<ButtonLink to="/targets" variant="primary">All companies</ButtonLink>}>
          This person may have been removed from the contact sheet.
        </EmptyState>
      </div>
    );
  }

  const channels = [
    c.work_email ? { href: `mailto:${c.work_email}`, icon: "mail" as const, label: "Work email", value: c.work_email } : null,
    c.personal_email ? { href: `mailto:${c.personal_email}`, icon: "mail" as const, label: "Personal email", value: c.personal_email } : null,
    c.phone ? { href: `tel:${c.phone}`, icon: "phone" as const, label: "Phone", value: c.phone } : null,
    c.company_phone ? { href: `tel:${c.company_phone}`, icon: "phone" as const, label: "Company phone", value: c.company_phone } : null,
    c.linkedin_url ? { href: c.linkedin_url, icon: "external" as const, label: "LinkedIn", value: c.linkedin_url.replace(/^https?:\/\/(www\.)?/, "") } : null,
  ].filter(Boolean) as { href: string; icon: "mail" | "phone" | "external"; label: string; value: string }[];

  const facts: [string, string | null][] = [
    ["Company", c.vendor], ["Title", c.title], ["Role", c.role], ["Tech", c.tech], ["Location", c.location], ["Priority", c.priority],
  ];

  return (
    <>
      <ButtonLink to={`/companies/${tid}`} variant="ghost" icon="arrowLeft" className="self-start -ml-2">Back to company</ButtonLink>

      <section className="rounded-[24px] zv-hero border border-line text-ink p-5 sm:p-8 flex flex-col md:flex-row md:items-center gap-5">
        <span aria-hidden="true" className="w-20 h-20 sm:w-24 sm:h-24 shrink-0 rounded-full bg-brand text-white flex items-center justify-center text-2xl sm:text-3xl font-bold">{initials(c.name)}</span>
        <div className="flex-1 min-w-0 flex flex-col gap-1">
          <span className="text-xs font-bold uppercase tracking-[0.08em] text-brand">{c.staffing ? "Vendor recruiter" : "Client recruiter"}</span>
          <h1 className="m-0 text-[28px] sm:text-[36px] leading-tight font-bold tracking-[-0.03em] break-words">{c.name || "Name not given"}</h1>
          <span className="text-sm text-body">{[c.title, c.vendor].filter(Boolean).join(DOT)}</span>
          <div className="flex flex-wrap gap-2 pt-2">
            {c.tech_match ? <span className="text-xs font-bold px-2.5 py-1 rounded-full bg-success-soft text-success">Matches our tech</span> : null}
            {c.priority ? <span className={`text-xs font-semibold px-2.5 py-1 rounded-md border ${priorityPill(c.priority)}`}>Priority {c.priority}</span> : null}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          {c.work_email || c.personal_email ? <ButtonLink href={`mailto:${c.work_email || c.personal_email}`} variant="primary" icon="mail">Email</ButtonLink> : null}
          {c.linkedin_url ? <ButtonLink href={c.linkedin_url} variant="secondary" iconRight="external" target="_blank" rel="noreferrer">LinkedIn</ButtonLink> : null}
        </div>
      </section>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4 items-start">
        <section aria-labelledby="reach" className="xl:col-span-2 bg-white border border-line rounded-[20px] p-4 sm:p-6 flex flex-col gap-4">
          <h2 id="reach" className="m-0 text-lg font-bold">How to reach</h2>
          {channels.length ? (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">{channels.map((ch) => <Channel key={ch.label} {...ch} />)}</div>
          ) : <p className="m-0 text-sm text-muted">No email, phone or LinkedIn on file.</p>}
          <dl className="m-0 grid grid-cols-2 md:grid-cols-3 gap-4 pt-2 border-t border-line-soft">
            {facts.map(([k, v]) => (
              <div key={k} className="flex flex-col gap-0.5 min-w-0 pt-3">
                <dt className="text-xs text-muted">{k}</dt>
                <dd className="m-0 text-sm font-semibold text-ink break-words">{v || "\u2014"}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section aria-labelledby="mates" className="bg-white border border-line rounded-[20px] p-4 sm:p-6 flex flex-col gap-3">
          <div className="flex items-baseline justify-between gap-2">
            <h2 id="mates" className="m-0 text-lg font-bold">Also at {c.vendor}</h2>
            {company ? <Link to={`/companies/${company.id}`} className="text-[13px] font-semibold text-brand no-underline hover:underline">Company</Link> : null}
          </div>
          {!colleagues.length ? <p className="m-0 text-sm text-muted">No one else on file.</p> : null}
          <ul className="m-0 p-0 list-none flex flex-col">
            {colleagues.map((p) => (
              <li key={p.id} className="border-t border-line-soft first:border-t-0">
                <Link to={`/recruiters/${tid}/${p.id}`} className="flex items-center gap-3 py-2.5 no-underline text-ink hover:text-brand">
                  <span aria-hidden="true" className="w-9 h-9 shrink-0 rounded-full bg-brand-soft text-brand-dark flex items-center justify-center text-xs font-bold">{initials(p.name)}</span>
                  <span className="flex-1 min-w-0 flex flex-col">
                    <span className="text-sm font-semibold truncate">{p.name || "Name not given"}</span>
                    <span className="text-xs text-muted truncate">{p.title || p.role || "\u2014"}</span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      </div>

      <section aria-labelledby="cjobs" className="bg-white border border-line rounded-[20px] p-4 sm:p-6 flex flex-col gap-3">
        <div className="flex items-baseline justify-between gap-2">
          <h2 id="cjobs" className="m-0 text-lg font-bold">Open jobs at {company?.name ?? c.vendor}</h2>
          {company ? <Link to={`/jobs?q=${encodeURIComponent(company.name)}`} className="text-[13px] font-semibold text-brand no-underline hover:underline whitespace-nowrap">See all{jobs.data ? ` ${jobs.data.total.toLocaleString("en-IN")}` : ""}</Link> : null}
        </div>
        {jobs.isLoading ? <LoadingRows rows={3} /> : null}
        {jobs.data && !jobs.data.items.length ? <p className="m-0 text-sm text-muted">No open jobs found for this company.</p> : null}
        <ul className="m-0 p-0 list-none grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
          {(jobs.data?.items ?? []).map((j) => (
            <li key={j.id}>
              <Link to={`/jobs/${j.id}`} className="h-full flex flex-col gap-1 p-4 rounded-2xl border border-line no-underline text-ink hover:border-brand">
                <span className="text-sm font-semibold line-clamp-2">{j.title ?? "(no title)"}</span>
                <span className="text-xs text-muted truncate">{locationText(j.location_raw, j.countries_allowed)}{DOT}{timeAgo(j.posted_at)}</span>
                {j.eligibility ? <span className="self-start mt-1 text-[11px] font-bold px-2 py-0.5 rounded-full bg-canvas text-body">{j.eligibility}</span> : null}
              </Link>
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}