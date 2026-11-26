import { useState } from "react";

/**
 * "Apply by email": one button per address the job post gives for applying (from the API's apply_emails).
 * A button opens the user's mail app with the address, a subject and a short message filled in; the resume is
 * attached by the user (browsers cannot attach files to a mailto: link). "Copy" puts the address on the clipboard.
 */
const SHOWN = 3;

function mailto(email: string, title: string | null, company: string | null, link: string | null): string {
  const role = title || "the open role";
  const at = company ? ` at ${company}` : "";
  const subject = `Application: ${role}${company ? ` – ${company}` : ""}`;
  const body =
    `Hello,\n\nI would like to apply for the ${role} position${at}.` +
    (link ? `\nJob posting: ${link}` : "") +
    "\n\nPlease find my resume attached.\n\nBest regards,\n";
  return `mailto:${email}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
}

function CopyButton({ text }: { text: string }) {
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
      aria-label={`Copy ${text}`}
      className="min-h-9 px-2.5 rounded-md border border-line bg-white text-xs font-semibold text-muted hover:text-body"
    >
      {done ? "Copied" : "Copy"}
    </button>
  );
}

export default function ApplyEmails({
  emails,
  title,
  company,
  link,
}: {
  emails: string[] | undefined;
  title: string | null;
  company: string | null;
  link: string | null;
}) {
  const [all, setAll] = useState(false);
  if (!emails || emails.length === 0) return null;
  const shown = all ? emails : emails.slice(0, SHOWN);
  return (
    <div className="flex flex-col gap-2" aria-label="Apply by email">
      <p className="m-0 text-xs font-semibold uppercase tracking-wide text-muted">Apply by email</p>
      <ul className="m-0 p-0 list-none flex flex-wrap gap-2">
        {shown.map((email) => (
          <li key={email} className="flex items-center gap-1.5">
            <a
              href={mailto(email, title, company, link)}
              className="inline-flex items-center gap-1.5 min-h-9 px-3 rounded-full border border-brand text-brand text-sm font-semibold no-underline hover:bg-brand hover:text-white break-all"
            >
              <span aria-hidden="true">✉</span>
              {email}
            </a>
            <CopyButton text={email} />
          </li>
        ))}
      </ul>
      {emails.length > SHOWN ? (
        <button type="button" onClick={() => setAll(!all)} className="self-start text-sm font-medium text-brand min-h-9">
          {all ? "Show fewer" : `+${emails.length - SHOWN} more`}
        </button>
      ) : null}
    </div>
  );
}
