import { useState, type InputHTMLAttributes, type ReactNode } from "react";

/** Pieces shared by the sign-in, create-account, forgot-password and reset-password screens. */

export const inputClass =
  "w-full min-h-11 box-border px-3 border border-line-strong rounded-lg text-sm bg-white text-ink " +
  "focus:outline-none focus:border-brand focus:ring-4 focus:ring-brand/10";

export const primaryButton =
  "min-h-11 w-full rounded-lg bg-brand text-white text-sm font-semibold border-0 cursor-pointer " +
  "hover:bg-brand-dark disabled:opacity-60 disabled:cursor-not-allowed";

export const linkButton = "p-0 bg-transparent border-0 text-sm font-semibold text-brand cursor-pointer hover:underline";

/** Two-column page: brand panel on the left (wide screens), the form card on the right. */
export function AuthShell({ title, subtitle, children }: { title: string; subtitle?: ReactNode; children: ReactNode }) {
  return (
    <main className="min-h-screen bg-canvas flex">
      <aside
        aria-hidden="true"
        className="hidden lg:flex w-[44%] max-w-[620px] flex-col justify-between p-12 text-white bg-[linear-gradient(160deg,var(--color-brand)_0%,var(--color-brand-dark)_55%,var(--color-forest)_100%)]"
      >
        <div className="flex items-center gap-2.5">
          <div className="w-9 h-9 rounded-xl bg-white/15 flex items-center justify-center"><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round"><path d="M5 5h14L5 19h14" /></svg></div>
          <div className="flex flex-col">
            <span className="font-display font-semibold text-base">Ziventra</span>
            <span className="text-xs text-white/75">Job Intelligence</span>
          </div>
        </div>

        <div className="flex flex-col gap-8">
          <h2 className="m-0 font-display text-[34px] leading-tight font-semibold tracking-tight">
            See which global tech roles your team can deliver from India, before everyone else does.
          </h2>
          <ul className="m-0 p-0 list-none flex flex-col gap-4 text-[15px] text-white/90">
            {[
              "Fresh jobs from company career sites and ATS boards, every hour",
              "AI reads every post for W2 / C2C, citizenship and India eligibility",
              "Target companies matched to their live openings",
              "Opportunities and market trends from real hiring signals",
            ].map((line) => (
              <li key={line} className="flex gap-3 items-start">
                <span className="mt-0.5 shrink-0 w-5 h-5 rounded-full bg-white/20 text-white flex items-center justify-center">
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M5 12l5 5L20 7" />
                  </svg>
                </span>
                {line}
              </li>
            ))}
          </ul>
        </div>

        <p className="m-0 text-xs text-white/60">© {new Date().getFullYear()} Ziventra</p>
      </aside>

      <div className="flex-1 flex items-center justify-center px-4 py-10">
        <div className="w-full max-w-[420px] flex flex-col gap-6">
          <div className="flex items-center gap-2.5 justify-center lg:hidden">
            <div aria-hidden="true" className="w-9 h-9 rounded-xl bg-brand text-white flex items-center justify-center"><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round"><path d="M5 5h14L5 19h14" /></svg></div>
            <div className="flex flex-col">
              <span className="font-display font-semibold text-base">Ziventra</span>
              <span className="text-xs text-muted">Job Intelligence</span>
            </div>
          </div>
          <section aria-labelledby="auth-title" className="bg-white border border-line rounded-2xl p-7 shadow-[var(--shadow-card)] flex flex-col gap-6">
            <div className="flex flex-col gap-1.5">
              <h1 id="auth-title" className="m-0 text-[24px] font-bold tracking-tight">{title}</h1>
              {subtitle ? <p className="m-0 text-sm text-muted">{subtitle}</p> : null}
            </div>
            {children}
          </section>
        </div>
      </div>
    </main>
  );
}

export function Field({ label, htmlFor, hint, hintId, action, children }: {
  label: ReactNode;
  htmlFor: string;
  hint?: ReactNode;
  hintId?: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-baseline justify-between gap-3">
        <label htmlFor={htmlFor} className="text-[13px] font-medium text-body">{label}</label>
        {action}
      </div>
      {children}
      {hint ? <span id={hintId} className="text-xs text-muted">{hint}</span> : null}
    </div>
  );
}

/** Password box with a Show / Hide button. */
export function PasswordInput(props: Omit<InputHTMLAttributes<HTMLInputElement>, "type" | "className">) {
  const [visible, setVisible] = useState(false);
  return (
    <div className="relative">
      <input {...props} type={visible ? "text" : "password"} className={`${inputClass} pr-12`} />
      <button
        type="button"
        onClick={() => setVisible((v) => !v)}
        aria-label={visible ? "Hide password" : "Show password"}
        aria-pressed={visible}
        aria-controls={props.id}
        className="absolute right-1 top-1/2 -translate-y-1/2 w-10 h-9 flex items-center justify-center rounded-md bg-transparent border-0 text-muted cursor-pointer hover:text-ink hover:bg-canvas"
      >
        {visible ? (
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94" />
            <path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19" />
            <path d="M14.12 14.12a3 3 0 1 1-4.24-4.24" /><path d="M1 1l22 22" />
          </svg>
        ) : (
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" /><circle cx="12" cy="12" r="3" />
          </svg>
        )}
      </button>
    </div>
  );
}

/** 0-4: length, mixed case, a digit, a symbol. */
export function passwordScore(pw: string): number {
  if (pw.length < 8) return 0;
  let score = 1;
  if (/[a-z]/.test(pw) && /[A-Z]/.test(pw)) score++;
  if (/\d/.test(pw)) score++;
  if (/[^A-Za-z0-9]/.test(pw) || pw.length >= 14) score++;
  return score;
}

const STRENGTH = [
  { label: "Too short", bar: "bg-line-strong", text: "text-muted" },
  { label: "Weak", bar: "bg-danger", text: "text-danger" },
  { label: "Fair", bar: "bg-warning", text: "text-warning" },
  { label: "Good", bar: "bg-chart-2", text: "text-brand-dark" },
  { label: "Strong", bar: "bg-brand", text: "text-success" },
];

export function PasswordStrength({ password }: { password: string }) {
  if (!password) return null;
  const score = passwordScore(password);
  const s = STRENGTH[score];
  return (
    <div className="flex items-center gap-3">
      <div aria-hidden="true" className="flex-1 grid grid-cols-4 gap-1">
        {[1, 2, 3, 4].map((i) => (
          <span key={i} className={`h-1.5 rounded-full ${i <= score ? s.bar : "bg-line"}`} />
        ))}
      </div>
      <span aria-live="polite" className={`text-xs font-semibold ${s.text}`}>Strength: {s.label}</span>
    </div>
  );
}

export function Alert({ tone, children }: { tone: "error" | "success"; children: ReactNode }) {
  const cls = tone === "error"
    ? "bg-danger-soft border-danger-line text-danger"
    : "bg-success-soft border-success/20 text-success";
  return <p role={tone === "error" ? "alert" : "status"} className={`m-0 p-3 rounded-lg border text-sm ${cls}`}>{children}</p>;
}
