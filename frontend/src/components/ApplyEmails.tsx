import { useEffect, useRef, useState } from "react";

/**
 * "Apply by email" button, shown next to "Apply now" when the job post gives an address to send a resume to
 * (the API's apply_emails). A click opens Gmail (Ziventra uses Google Workspace) in a new tab with a new message:
 * address, subject and a short text filled in. With several addresses the first is on the button and "+N" lists all
 * of them (each opens Gmail, with Copy). The resume is attached by the user (a link cannot attach files).
 * mailto() and outlook() stay here in case another mailbox is needed later.
 */
function parts(title: string | null, company: string | null, link: string | null) {
  const role = title || "the open role";
  const at = company ? ` at ${company}` : "";
  const subject = `Application: ${role}${company ? ` – ${company}` : ""}`;
  const body =
    `Hello,\n\nI would like to apply for the ${role} position${at}.` +
    (link ? `\nJob posting: ${link}` : "") +
    "\n\nPlease find my resume attached.\n\nBest regards,\n";
  return { subject, body };
}

/** The computer's default mail app (needs a mail app set up on the computer). */
export function mailto(email: string, title: string | null, company: string | null, link: string | null): string {
  const { subject, body } = parts(title, company, link);
  return `mailto:${email}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
}

/** Gmail in the browser: a new message with the address, subject and text filled in. */
function gmail(email: string, title: string | null, company: string | null, link: string | null): string {
  const { subject, body } = parts(title, company, link);
  const p = new URLSearchParams({ view: "cm", fs: "1", to: email, su: subject, body });
  return `https://mail.google.com/mail/?${p.toString()}`;
}

/** Outlook on the web (Microsoft 365 work accounts). */
export function outlook(email: string, title: string | null, company: string | null, link: string | null): string {
  const { subject, body } = parts(title, company, link);
  const p = new URLSearchParams({ to: email, subject, body });
  return `https://outlook.office.com/mail/deeplink/compose?${p.toString()}`;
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
      className="shrink-0 min-h-9 px-2.5 rounded-md border border-line bg-white text-xs font-semibold text-muted hover:text-body"
    >
      {done ? "Copied" : "Copy"}
    </button>
  );
}

const ICON = (
  <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <rect x="3" y="5" width="18" height="14" rx="2" />
    <path d="M3 7l9 6 9-6" />
  </svg>
);

export default function ApplyEmailButton({
  emails,
  title,
  company,
  link,
  shape = "pill",
}: {
  emails: string[] | undefined;
  title: string | null;
  company: string | null;
  link: string | null;
  shape?: "pill" | "rect";
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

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

  if (!emails || emails.length === 0) return null;
  const round = shape === "pill" ? "rounded-xl" : "rounded-xl";
  const cls = `inline-flex items-center gap-2 min-h-11 px-4 border border-line-strong bg-white text-ink text-sm font-semibold no-underline hover:bg-hover hover:border-brand ${round}`;
  const [first, ...others] = emails;

  return (
    <div ref={box} className="relative inline-flex items-center gap-1.5">
      <a href={gmail(first, title, company, link)} target="_blank" rel="noreferrer" title={`Write to ${first} in Gmail`} className={cls}>
        {ICON}
        Apply by email
      </a>
      {others.length ? (
        <button
          type="button"
          aria-haspopup="true"
          aria-expanded={open}
          aria-label={`${others.length} more e-mail address${others.length > 1 ? "es" : ""}`}
          onClick={() => setOpen(!open)}
          className={`inline-flex items-center gap-1 min-h-11 px-3 border border-line-strong bg-white text-ink text-sm font-semibold hover:bg-hover ${round}`}
        >
          +{others.length}
          <svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className={open ? "rotate-180" : ""}>
            <path d="M6 9l6 6 6-6" />
          </svg>
        </button>
      ) : null}
      {open ? (
        <ul className="absolute right-0 top-full z-20 mt-2 w-[min(360px,85vw)] m-0 p-2 list-none bg-white border border-line rounded-xl shadow-[var(--shadow-pop)] flex flex-col gap-1">
          <li className="px-2 pt-1 pb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">Also in the post</li>
          {emails.map((email) => (
            <li key={email} className="flex items-center gap-2">
              <a
                href={gmail(email, title, company, link)}
                target="_blank"
                rel="noreferrer"
                onClick={() => setOpen(false)}
                className="flex-1 min-w-0 min-h-10 px-2 rounded-lg flex items-center text-sm font-medium text-brand no-underline hover:bg-hover break-all"
              >
                {email}
              </a>
              <CopyButton text={email} />
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
