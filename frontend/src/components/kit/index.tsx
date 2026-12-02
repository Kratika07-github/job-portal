/**
 * Copper & Ink component kit: the only place buttons, cards, badges, stats, tabs, states and table styles are defined.
 * Pages compose these; they should not hand-roll colours.
 */
import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { ApiError } from "../../api";
import Icon, { type IconName } from "./Icon";

export { Icon };
export type { IconName };

/* ---------- class helpers shared by forms and tables ---------- */

export const inputCls =
  "min-h-11 box-border w-full px-3 border border-line-strong rounded-xl text-sm bg-white text-ink placeholder:text-subtle focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20";
export const selectCls = `${inputCls} pr-8 cursor-pointer`;
export const labelCls = "text-[13px] font-semibold text-body";
export const thCls = "py-3 px-3 text-left text-xs font-semibold uppercase tracking-wide text-muted bg-[#F7F4F0] border-b border-line whitespace-nowrap";
export const tdCls = "py-3 px-3 border-b border-line-soft align-middle";

/* ---------- buttons ---------- */

type Variant = "primary" | "secondary" | "ghost" | "danger" | "lime" | "dark";
type Size = "sm" | "md";

const VARIANTS: Record<Variant, string> = {
  primary: "bg-brand text-white border border-brand hover:bg-brand-dark",
  secondary: "bg-white text-ink border border-line-strong hover:bg-hover",
  ghost: "bg-transparent text-body border border-transparent hover:bg-hover",
  danger: "bg-white text-danger border border-danger-line hover:bg-danger-soft",
  lime: "bg-brand text-white border border-brand hover:bg-brand-dark",
  dark: "bg-forest text-white border border-forest hover:bg-forest-2",
};
const SIZES: Record<Size, string> = { sm: "min-h-9 px-3.5 text-[13px] gap-1.5 rounded-full", md: "min-h-11 px-5 text-sm gap-2 rounded-full" };

export function btnCls(variant: Variant = "secondary", size: Size = "md") {
  return `inline-flex items-center justify-center font-semibold no-underline cursor-pointer whitespace-nowrap transition-colors disabled:opacity-60 disabled:cursor-not-allowed ${VARIANTS[variant]} ${SIZES[size]}`;
}

export function Button({ variant = "secondary", size = "md", icon, children, className = "", ...rest }: {
  variant?: Variant; size?: Size; icon?: IconName; children?: ReactNode; className?: string;
} & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button type="button" className={`${btnCls(variant, size)} ${className}`} {...rest}>
      {icon ? <Icon name={icon} size={size === "sm" ? 15 : 17} /> : null}
      {children}
    </button>
  );
}

export function ButtonLink({ to, href, variant = "secondary", size = "md", icon, iconRight, children, className = "", ...rest }: {
  to?: string; href?: string; variant?: Variant; size?: Size; icon?: IconName; iconRight?: IconName; children: ReactNode; className?: string;
} & React.AnchorHTMLAttributes<HTMLAnchorElement>) {
  const inner = (
    <>
      {icon ? <Icon name={icon} size={size === "sm" ? 15 : 17} /> : null}
      {children}
      {iconRight ? <Icon name={iconRight} size={size === "sm" ? 14 : 16} /> : null}
    </>
  );
  const cls = `${btnCls(variant, size)} ${className}`;
  if (to) return <Link to={to} className={cls} {...rest}>{inner}</Link>;
  return <a href={href} target="_blank" rel="noreferrer" className={cls} {...rest}>{inner}</a>;
}

/* ---------- surfaces ---------- */

export function Card({ children, className = "", padded = true, as: Tag = "section", ...rest }: {
  children: ReactNode; className?: string; padded?: boolean; as?: "section" | "div" | "article" | "aside";
} & React.HTMLAttributes<HTMLElement>) {
  return (
    <Tag className={`bg-white border border-line rounded-2xl shadow-[var(--shadow-card)] ${padded ? "p-5 sm:p-6" : ""} ${className}`} {...rest}>
      {children}
    </Tag>
  );
}

export function CardHeader({ title, subtitle, action, id }: { title: ReactNode; subtitle?: ReactNode; action?: ReactNode; id?: string }) {
  return (
    <div className="flex items-start justify-between gap-3">
      <div className="flex-1 flex flex-col gap-0.5 min-w-0">
        <h2 id={id} className="m-0 text-base font-bold tracking-tight text-ink">{title}</h2>
        {subtitle ? <p className="m-0 text-[13px] text-muted">{subtitle}</p> : null}
      </div>
      {action ? <div className="shrink-0 flex flex-wrap items-center justify-end gap-2">{action}</div> : null}
    </div>
  );
}

export function PageHeader({ title, subtitle, eyebrow, actions }: { title: ReactNode; subtitle?: ReactNode; eyebrow?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div className="flex flex-col gap-1 min-w-0">
        {eyebrow ? <span className="text-[13px] font-semibold text-brand">{eyebrow}</span> : null}
        <h1 className="m-0 text-[26px] sm:text-[30px] font-bold tracking-[-0.02em] text-ink leading-tight">{title}</h1>
        {subtitle ? <p className="m-0 text-sm text-muted max-w-[760px]">{subtitle}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  );
}

/* ---------- stats ---------- */

export function StatCard({ label, value, hint, icon, tone = "light", to, loading }: {
  label: string; value: ReactNode; hint?: ReactNode; icon?: IconName; tone?: "light" | "dark" | "brand"; to?: string; loading?: boolean;
}) {
  const dark = tone === "dark";
  const surface = dark ? "bg-forest text-white border-forest" : tone === "brand" ? "bg-brand-soft border-[#F3CDB9]" : "bg-white border-line";
  const body = (
    <>
      <div className="flex items-center justify-between gap-2">
        <span className={`text-[13px] font-semibold ${dark ? "text-on-forest" : "text-muted"}`}>{label}</span>
        {icon ? (
          <span className={`w-8 h-8 rounded-full flex items-center justify-center ${dark ? "bg-brand text-white" : "bg-brand-soft text-brand"}`}>
            <Icon name={icon} size={16} />
          </span>
        ) : null}
      </div>
      {loading ? <span className="skeleton block h-8 w-24 rounded-md" /> : (
        <span className="text-[28px] font-bold leading-none tracking-tight tnum">{value}</span>
      )}
      {hint ? <span className={`text-xs ${dark ? "text-on-forest-muted" : "text-muted"}`}>{hint}</span> : null}
    </>
  );
  const cls = `flex flex-col gap-2.5 p-5 rounded-[20px] border shadow-[var(--shadow-card)] no-underline ${surface} ${dark ? "" : "text-ink"}`;
  return to ? <Link to={to} className={`${cls} hover:border-brand`}>{body}</Link> : <div className={cls}>{body}</div>;
}

export function MiniStat({ label, value, hint }: { label: string; value: ReactNode; hint?: ReactNode }) {
  return (
    <div className="flex flex-col gap-1 min-w-0">
      <span className="text-xs font-semibold text-muted">{label}</span>
      <span className="text-xl font-bold tnum text-ink leading-tight">{value}</span>
      {hint ? <span className="text-xs text-muted">{hint}</span> : null}
    </div>
  );
}

/* ---------- badges ---------- */

export type Tone = "neutral" | "brand" | "success" | "warning" | "danger" | "info" | "orange" | "teal" | "dark" | "lime";
const TONES: Record<Tone, string> = {
  neutral: "bg-[#F0ECE6] text-body",
  brand: "bg-brand-soft text-brand-dark",
  success: "bg-success-soft text-success",
  warning: "bg-warning-soft text-warning",
  danger: "bg-danger-soft text-danger",
  info: "bg-info-soft text-info",
  orange: "bg-orange-soft text-orange",
  teal: "bg-teal-soft text-teal",
  dark: "bg-forest text-white",
  lime: "bg-lime text-forest",
};

export function Badge({ children, tone = "neutral", dot = false, title, className = "" }: {
  children: ReactNode; tone?: Tone; dot?: boolean; title?: string; className?: string;
}) {
  return (
    <span title={title} className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-xs font-semibold whitespace-nowrap ${TONES[tone]} ${className}`}>
      {dot ? <span aria-hidden="true" className="w-1.5 h-1.5 rounded-full bg-current" /> : null}
      {children}
    </span>
  );
}

export function LetterTile({ name, size = 40, dark = true }: { name: string | null | undefined; size?: number; dark?: boolean }) {
  const letter = (name ?? "?").trim().charAt(0).toUpperCase() || "?";
  return (
    <span
      aria-hidden="true"
      style={{ width: size, height: size, fontSize: Math.round(size * 0.42) }}
      className={`shrink-0 rounded-xl flex items-center justify-center font-bold ${dark ? "bg-forest text-white" : "bg-brand-soft text-brand-dark"}`}
    >
      {letter}
    </span>
  );
}

/* ---------- tabs & toggles ---------- */

export function Segmented<T extends string>({ value, options, onChange, label }: {
  value: T; options: { value: T; label: ReactNode }[]; onChange: (v: T) => void; label: string;
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex p-1 rounded-xl bg-[#F0ECE6] gap-1">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={value === o.value}
          onClick={() => onChange(o.value)}
          className={`min-h-9 px-3 rounded-lg text-[13px] font-semibold cursor-pointer border-0 inline-flex items-center gap-1.5 ${
            value === o.value ? "bg-white text-ink shadow-[var(--shadow-card)]" : "bg-transparent text-muted hover:text-ink"
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function ToggleChip({ on, onClick, children, title }: { on: boolean; onClick: () => void; children: ReactNode; title?: string }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      title={title}
      onClick={onClick}
      className={`inline-flex items-center gap-1.5 min-h-9 px-3 rounded-full text-[13px] font-semibold cursor-pointer border ${
        on ? "bg-forest text-white border-forest" : "bg-white text-body border-line-strong hover:border-brand"
      }`}
    >
      {children}
    </button>
  );
}

/* ---------- states ---------- */

export function Skeleton({ className = "h-4 w-full" }: { className?: string }) {
  return <span aria-hidden="true" className={`skeleton block rounded-md ${className}`} />;
}

export function LoadingRows({ rows = 4, label = "Loading" }: { rows?: number; label?: string }) {
  return (
    <div role="status" aria-label={label} className="flex flex-col gap-3">
      {Array.from({ length: rows }, (_, i) => <Skeleton key={i} className={`h-4 ${i % 2 ? "w-3/4" : "w-full"}`} />)}
    </div>
  );
}

export function EmptyState({ icon = "search", title, children, action }: { icon?: IconName; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center text-center gap-2 py-10 px-4">
      <span className="w-12 h-12 rounded-2xl bg-brand-soft text-brand flex items-center justify-center"><Icon name={icon} size={22} /></span>
      <p className="m-0 font-bold text-ink">{title}</p>
      {children ? <p className="m-0 text-sm text-muted max-w-[420px]">{children}</p> : null}
      {action ? <div className="mt-2">{action}</div> : null}
    </div>
  );
}

/** Plain-language error. 401 is handled globally (back to sign-in); others get a readable sentence and an optional retry. */
export function ErrorState({ error, onRetry, compact = false }: { error: unknown; onRetry?: () => void; compact?: boolean }) {
  const status = error instanceof ApiError ? error.status : 0;
  const detail = error instanceof Error ? error.message : String(error);
  const text = status === 403
    ? "You don't have access to this information."
    : status === 404
      ? "This item could not be found. It may have been removed."
      : status === 0 || status >= 500
        ? "The server could not be reached or had a problem. Please try again in a moment."
        : "Something went wrong while loading this.";
  return (
    <div role="alert" className={`flex items-start gap-3 rounded-xl bg-danger-soft border border-danger-line text-danger ${compact ? "p-3 text-[13px]" : "p-4 text-sm"}`}>
      <Icon name="alert" size={18} className="mt-0.5" />
      <div className="flex-1 min-w-0 flex flex-col gap-1">
        <span className="font-semibold">{text}</span>
        <span className="text-xs opacity-80 break-words">Details: {detail}</span>
      </div>
      {onRetry ? <Button size="sm" variant="danger" onClick={onRetry}>Retry</Button> : null}
    </div>
  );
}

export function Banner({ tone = "info", icon, children, action }: { tone?: "info" | "warning" | "success" | "brand"; icon?: IconName; children: ReactNode; action?: ReactNode }) {
  const cls = {
    info: "bg-info-soft text-info border-[#C9DFEE]",
    warning: "bg-warning-soft text-warning border-[#F0DDB4]",
    success: "bg-success-soft text-success border-[#C7E6D3]",
    brand: "bg-brand-soft text-brand-dark border-[#F3CDB9]",
  }[tone];
  return (
    <div role="status" className={`flex flex-wrap items-center gap-3 px-4 py-3 rounded-xl border text-sm ${cls}`}>
      <Icon name={icon ?? (tone === "warning" ? "alert" : "info")} size={18} />
      <div className="flex-1 min-w-[200px]">{children}</div>
      {action}
    </div>
  );
}

/* ---------- pagination ---------- */

function pageList(page: number, pages: number): (number | "â€¦")[] {
  if (pages <= 7) return Array.from({ length: pages }, (_, i) => i + 1);
  const out: (number | "â€¦")[] = [1];
  const lo = Math.max(2, page - 1), hi = Math.min(pages - 1, page + 1);
  if (lo > 2) out.push("â€¦");
  for (let p = lo; p <= hi; p++) out.push(p);
  if (hi < pages - 1) out.push("â€¦");
  out.push(pages);
  return out;
}

export function Pagination({ page, pages, onPage, summary }: { page: number; pages: number; onPage: (p: number) => void; summary?: ReactNode }) {
  const btn = "min-w-10 min-h-10 px-2 rounded-xl text-sm font-semibold cursor-pointer border inline-flex items-center justify-center";
  return (
    <nav aria-label="Pagination" className="flex flex-wrap items-center justify-between gap-3 text-sm text-muted">
      <span>{summary}</span>
      {pages > 1 ? (
        <div className="flex items-center gap-1.5">
          <button type="button" aria-label="Previous page" disabled={page <= 1} onClick={() => onPage(page - 1)} className={`${btn} bg-white border-line-strong text-body disabled:opacity-40 disabled:cursor-not-allowed`}>
            <Icon name="chevronLeft" size={16} />
          </button>
          {pageList(page, pages).map((p, i) =>
            p === "â€¦" ? <span key={`e${i}`} className="px-1">â€¦</span> : (
              <button
                key={p}
                type="button"
                aria-current={p === page ? "page" : undefined}
                onClick={() => onPage(p)}
                className={`${btn} ${p === page ? "bg-forest text-white border-forest" : "bg-white border-line-strong text-body hover:border-brand"}`}
              >
                {p}
              </button>
            ),
          )}
          <button type="button" aria-label="Next page" disabled={page >= pages} onClick={() => onPage(page + 1)} className={`${btn} bg-white border-line-strong text-body disabled:opacity-40 disabled:cursor-not-allowed`}>
            <Icon name="chevronRight" size={16} />
          </button>
        </div>
      ) : null}
    </nav>
  );
}

/* ---------- misc ---------- */

export function KeyValue({ items, cols = 2 }: { items: { k: ReactNode; v: ReactNode }[]; cols?: 2 | 3 | 4 }) {
  const grid = { 2: "sm:grid-cols-2", 3: "sm:grid-cols-3", 4: "sm:grid-cols-2 lg:grid-cols-4" }[cols];
  return (
    <dl className={`m-0 grid grid-cols-1 ${grid} gap-px bg-line border border-line rounded-xl overflow-hidden`}>
      {items.map((it, i) => (
        <div key={i} className="bg-white px-4 py-3 min-w-0">
          <dt className="text-xs font-semibold text-muted">{it.k}</dt>
          <dd className="m-0 mt-1 text-sm font-semibold text-ink break-words">{it.v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function SectionLink({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link to={to} className="inline-flex items-center gap-1 text-[13px] font-semibold text-brand no-underline hover:underline">
      {children}<Icon name="arrowRight" size={14} />
    </Link>
  );
}
