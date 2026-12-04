import type { ReactNode } from "react";

import { Badge, Card as KitCard, ErrorState, Icon, LoadingRows, PageHeader as KitPageHeader } from "./kit";

/* Thin wrappers kept so every page shares the Copper & Ink kit (components/kit). */

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <KitCard className={className}>{children}</KitCard>;
}

export function PageHeader({ title, subtitle, action }: { title: string; subtitle?: ReactNode; action?: ReactNode }) {
  return <KitPageHeader title={title} subtitle={subtitle} actions={action} />;
}

/** A page header one level down (a tab inside a page, e.g. the Reports tabs). */
export function SubHeader({ title, subtitle, action }: { title: string; subtitle?: ReactNode; action?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div className="flex flex-col gap-1">
        <h2 className="m-0 text-xl font-bold tracking-tight text-ink">{title}</h2>
        {subtitle ? <p className="m-0 text-sm text-muted">{subtitle}</p> : null}
      </div>
      {action}
    </header>
  );
}

export function SectionTitle({ id, children }: { id?: string; children: ReactNode }) {
  return (
    <h2 id={id} className="m-0 text-base font-bold tracking-tight text-ink">
      {children}
    </h2>
  );
}

export const SOURCE_NAMES: Record<string, string> = {
  himalayas: "Himalayas",
  jobicy: "Jobicy",
  remoteok: "RemoteOK",
  greenhouse: "Greenhouse",
  lever: "Lever",
  ashby: "Ashby",
  workday: "Workday",
  smartrecruiters: "SmartRecruiters",
  oracle: "Oracle",
  eightfold: "Eightfold",
  jibe: "Jibe (iCIMS)",
  phenom: "Phenom",
  successfactors: "SuccessFactors",
  radancy: "Radancy",
  careerpage: "Careers page",
  sitemap: "Careers sitemap",
  workable_board: "Workable (company page)",
  dayforce: "Dayforce",
  cybercoders: "CyberCoders",
  healthcaresupport: "HealthCare Support",
  adeccogroup: "Adecco Group sites",
  judge: "Judge Group",
  avionte: "Avionte",
  amazon: "Amazon",
  gem: "Gem",
  kpmg: "KPMG US",
  techmahindra: "Tech Mahindra",
  gdkn: "GDKN",
  haley: "Haley job boards",
  personio: "Personio",
  teamtailor: "Teamtailor",
  breezy: "Breezy HR",
  bamboohr: "BambooHR",
  rippling: "Rippling",
  apple: "Apple",
  paylocity: "Paylocity boards",
  atlassian: "Atlassian",
  collabera: "Collabera",
  workable: "Workable",
  recruitee: "Recruitee",
  weworkremotely: "We Work Remotely",
  workingnomads: "Working Nomads",
  hnhiring: "HN Who is hiring",
};

export function sourceName(source: string): string {
  return SOURCE_NAMES[source] ?? source;
}

/** Job board / ATS name (Greenhouse, Phenom, SuccessFactors ...): teal outline chip with a small boards icon. */
export function SourceBadge({ source }: { source: string }) {
  return (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border border-brand/20 bg-white text-brand-dark text-xs font-semibold whitespace-nowrap">
      <Icon name="layers" size={12} strokeWidth={2.2} className="text-brand" />
      {sourceName(source)}
    </span>
  );
}

const STATUS: Record<string, { label: string; tone: "success" | "info" | "danger" | "neutral" }> = {
  ok: { label: "OK", tone: "success" },
  running: { label: "Running", tone: "info" },
  failed: { label: "Failed", tone: "danger" },
  never_run: { label: "Never run", tone: "neutral" },
};

export function StatusPill({ status }: { status: string }) {
  const s = STATUS[status] ?? { label: status, tone: "neutral" as const };
  return <Badge tone={s.tone} dot>{s.label}</Badge>;
}

export function Chip({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "brand" }) {
  return <Badge tone={tone}>{children}</Badge>;
}

export function ErrorBox({ error }: { error: unknown }) {
  return <ErrorState error={error} />;
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return <LoadingRows rows={3} label={label} />;
}
