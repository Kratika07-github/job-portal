import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { fetchJobVendorContacts, type VendorContact } from "../api";

/**
 * Vendor contacts from Ziventra's contact sheet (python -m app.targets.contacts import).
 *
 * Each person is reached by work email if there is one, else personal email, else LinkedIn; phones are shown too.
 * ContactVendorButton sits next to "Apply now": the best contact for the job (the API ranks them) is on the button,
 * "+N" lists everyone. ContactList is the same list, used on the Targets page.
 */

type MailText = { subject: string; body: string };

function firstName(name: string | null): string {
  return (name || "").trim().split(/\s+/)[0] || "there";
}

/** Text for a consultant pitch on a job; a partnership note when there is no job (Targets page). */
export function mailText(c: VendorContact, job?: { title: string | null; link: string | null }): MailText {
  if (job) {
    const role = job.title || "open";
    return {
      subject: `Ziventra – consultant for ${role}`,
      body:
        `Hi ${firstName(c.name)},\n\nRegarding your ${role} requirement` +
        (job.link ? ` (${job.link})` : "") +
        ", we have a matching consultant available through Ziventra on C2C. Happy to share the profile.\n\nBest regards,\n",
    };
  }
  return {
    subject: `Ziventra – partnership with ${c.vendor}`,
    body:
      `Hi ${firstName(c.name)},\n\nZiventra works with IT consultants on C2C and would like to support ${c.vendor}` +
      " on your open requirements. Could we set up a short call?\n\nBest regards,\n",
  };
}

function gmail(to: string, t: MailText): string {
  const p = new URLSearchParams({ view: "cm", fs: "1", to, su: t.subject, body: t.body });
  return `https://mail.google.com/mail/?${p.toString()}`;
}

function bestEmail(c: VendorContact): string | null {
  return c.work_email || c.personal_email;
}

function CopyButton({ text, label }: { text: string; label: string }) {
  const [done, setDone] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setDone(true);
      setTimeout(() => setDone(false), 1500);
    } catch {
      setDone(false);
    }
  }
  return (
    <button
      type="button"
      onClick={copy}
      aria-label={`Copy ${label}`}
      className="shrink-0 min-h-8 px-2 rounded-md border border-line bg-white text-xs font-semibold text-muted hover:text-body"
    >
      {done ? "Copied" : "Copy"}
    </button>
  );
}

const link = "inline-flex items-center min-h-8 px-2 rounded-md text-xs font-semibold text-brand no-underline hover:bg-hover";

/** One person: name, title · role, tech, then email / LinkedIn / phone actions. */
function ContactRow({ c, job }: { c: VendorContact; job?: { title: string | null; link: string | null } }) {
  const email = bestEmail(c);
  const text = mailText(c, job);
  const meta = [c.title, c.role].filter(Boolean).join(" · ");
  return (
    <li className="flex flex-col gap-1 px-2 py-2 rounded-lg hover:bg-hover">
      <div className="flex items-baseline gap-2 flex-wrap">
        <span className="text-sm font-semibold text-body">{c.name || "Unnamed contact"}</span>
        {c.priority ? <span className="text-[11px] font-semibold text-muted">{c.priority}</span> : null}
        {c.tech ? (
          <span className={`text-[11px] px-1.5 rounded ${c.tech_match ? "bg-success-soft text-success" : "bg-line-soft text-muted"}`}>
            {c.tech}
          </span>
        ) : null}
      </div>
      {meta || c.location ? (
        <div className="text-xs text-muted">{[meta, c.location].filter(Boolean).join(" — ")}</div>
      ) : null}
      <div className="flex items-center gap-1 flex-wrap">
        {email ? (
          <>
            <a href={gmail(email, text)} target="_blank" rel="noreferrer" className={`${link} break-all`} title="Write in Gmail">
              {email}
            </a>
            {!c.work_email ? <span className="text-[11px] text-muted">personal</span> : null}
            <CopyButton text={email} label={`email of ${c.name || "contact"}`} />
          </>
        ) : null}
        {c.linkedin_url ? (
          <a href={c.linkedin_url} target="_blank" rel="noreferrer" className={link}>
            LinkedIn
          </a>
        ) : null}
        {c.phone ? (
          <a href={`tel:${c.phone.replace(/[^\d+]/g, "")}`} className={link}>
            {c.phone}
          </a>
        ) : null}
        {c.company_phone && c.company_phone !== c.phone ? (
          <a href={`tel:${c.company_phone.replace(/[^\d+]/g, "")}`} className={link}>
            {c.company_phone} <span className="ml-1 font-normal text-muted">company</span>
          </a>
        ) : null}
      </div>
    </li>
  );
}

export function ContactList({ contacts, job }: { contacts: VendorContact[]; job?: { title: string | null; link: string | null } }) {
  return (
    <ul className="m-0 p-0 list-none flex flex-col gap-0.5">
      {contacts.map((c) => (
        <ContactRow key={c.id} c={c} job={job} />
      ))}
    </ul>
  );
}

const ICON = (
  <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <circle cx="12" cy="8" r="4" />
    <path d="M4 21c0-4 4-6 8-6s8 2 8 6" />
  </svg>
);

/**
 * Next to Apply now: best contact on the button (Gmail, or LinkedIn when there is no email). "Contact vendor" for a
 * staffing firm, "Contact recruiter" for an end client, integrator or MSP.
 */
export default function ContactVendorButton({
  jobId,
  title,
  link,
  shape = "pill",
}: {
  jobId: number | string;
  title: string | null;
  link: string | null;
  shape?: "pill" | "rect";
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const q = useQuery({ queryKey: ["job-vendor-contacts", String(jobId)], queryFn: () => fetchJobVendorContacts(jobId), staleTime: 5 * 60_000 });

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const contacts = (q.data || []).filter((c) => c.channel);
  if (contacts.length === 0) return null;
  const best = contacts[0];
  const email = bestEmail(best);
  const job = { title, link };
  const round = shape === "pill" ? "rounded-xl" : "rounded-xl";
  const cls = `inline-flex items-center gap-2 min-h-11 px-4 border border-line-strong bg-white text-ink text-sm font-semibold no-underline hover:bg-hover hover:border-brand ${round}`;
  const who = best.name ? ` ${firstName(best.name)}` : "";
  const href = email ? gmail(email, mailText(best, job)) : (best.linkedin_url as string);
  const hint = email ? `Write to ${best.name || email} (${best.vendor}) in Gmail` : `Open ${best.name || "contact"}'s LinkedIn`;
  const label = best.staffing ? "Contact vendor" : "Contact recruiter";

  return (
    <div ref={box} className="relative inline-flex items-center gap-1.5">
      <a href={href} target="_blank" rel="noreferrer" title={hint} className={cls}>
        {ICON}
        {label}{who}
        {!email ? <span className="text-xs font-normal">(LinkedIn)</span> : null}
      </a>
      {contacts.length > 1 ? (
        <button
          type="button"
          aria-haspopup="true"
          aria-expanded={open}
          aria-label={`${contacts.length - 1} more contacts at ${best.vendor}`}
          onClick={() => setOpen(!open)}
          className={`inline-flex items-center gap-1 min-h-11 px-3 border border-line-strong bg-white text-ink text-sm font-semibold hover:bg-hover ${round}`}
        >
          +{contacts.length - 1}
          <svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className={open ? "rotate-180" : ""}>
            <path d="M6 9l6 6 6-6" />
          </svg>
        </button>
      ) : null}
      {open ? (
        <div className="absolute right-0 top-full z-20 mt-2 w-[min(420px,90vw)] max-h-[60vh] overflow-auto p-2 bg-white border border-line rounded-xl shadow-[var(--shadow-pop)]">
          <div className="px-2 pt-1 pb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">
            {best.vendor} · {contacts.length} contacts, best first
          </div>
          <ContactList contacts={contacts} job={job} />
        </div>
      ) : null}
    </div>
  );
}
