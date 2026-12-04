import type { ReactNode } from "react";

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`bg-white border border-line rounded-xl p-6 ${className}`}>{children}</section>;
}

export function PageHeader({ title, subtitle, action }: { title: string; subtitle?: ReactNode; action?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div className="flex flex-col gap-1.5">
        <h1 className="m-0 font-display text-[28px] font-semibold tracking-tight">{title}</h1>
        {subtitle ? <p className="m-0 text-sm text-muted">{subtitle}</p> : null}
      </div>
      {action}
    </header>
  );
}

/** PageHeader inside another page (a tab of Reports): same layout, one heading level lower. */
export function SubHeader({ title, subtitle, action }: { title: string; subtitle?: ReactNode; action?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div className="flex flex-col gap-1">
        <h2 className="m-0 font-display text-xl font-semibold">{title}</h2>
        {subtitle ? <p className="m-0 text-sm text-muted">{subtitle}</p> : null}
      </div>
      {action}
    </header>
  );
}

export function SectionTitle({ id, children }: { id?: string; children: ReactNode }) {
  return (
    <h2 id={id} className="m-0 font-display text-lg font-semibold">
      {children}
    </h2>
  );
}

const SOURCE_TONES: Record<string, string> = {
  himalayas: "bg-brand-soft text-brand-dark",
  jobicy: "bg-[#E7F6EC] text-[#11692F]",
  remoteok: "bg-[#F4EBFF] text-[#5B21B6]",
  greenhouse: "bg-[#E6F4F1] text-[#0B5D4B]",
  lever: "bg-[#FDF0E6] text-[#8A3B0B]",
  ashby: "bg-[#EEF0F3] text-[#1F2A44]",
  workday: "bg-[#FFF4E5] text-[#7A4B00]",
  smartrecruiters: "bg-[#EAF7F2] text-[#0B5D44]",
  oracle: "bg-[#FDEEEE] text-[#9B1C1C]",
  eightfold: "bg-[#F1EDFD] text-[#4C2A9E]",
  jibe: "bg-[#E9F7FB] text-[#0E5A73]",
  phenom: "bg-[#FFF4E5] text-[#8A4B00]",
  successfactors: "bg-[#EAF3EC] text-[#1F5A2E]",
  radancy: "bg-[#FDF2E9] text-[#7A3E10]",
  careerpage: "bg-[#EEF2F6] text-[#344054]",
  sitemap: "bg-[#EEF6F2] text-[#2D4A3E]",
  workable_board: "bg-[#E8F1FD] text-[#1D4E89]",
  dayforce: "bg-[#F3EEFB] text-[#4B2C82]",
  cybercoders: "bg-[#EAF4FB] text-[#16507A]",
  healthcaresupport: "bg-[#EAF6F4] text-[#1D5C52]",
  adeccogroup: "bg-[#FDEDEE] text-[#8A1F2B]",
  judge: "bg-[#EEF1F8] text-[#2B3A67]",
  avionte: "bg-[#F1F7EC] text-[#3B5A1E]",
  amazon: "bg-[#FFF4E0] text-[#8A4B00]",
  gem: "bg-[#F3EEFB] text-[#5B3A91]",
  kpmg: "bg-[#E8F0FB] text-[#00338D]",
  techmahindra: "bg-[#FBECEE] text-[#8E1B2B]",
  gdkn: "bg-[#EAF1FB] text-[#1D4E89]",
  haley: "bg-[#EEF6EC] text-[#2F6B2A]",
  personio: "bg-[#EEF0FB] text-[#2E3A8C]",
  teamtailor: "bg-[#FDEEF4] text-[#8C2A55]",
  breezy: "bg-[#E8F7FB] text-[#1D6A80]",
  bamboohr: "bg-[#EDF7E6] text-[#3B6E1F]",
  rippling: "bg-[#F6EEFA] text-[#5E2B78]",
  apple: "bg-[#F2F2F4] text-[#1D1D1F]",
  paylocity: "bg-[#FFF1E6] text-[#B45309]",
  atlassian: "bg-[#E9F2FF] text-[#0C66E4]",
  collabera: "bg-[#EDE9FE] text-[#5B21B6]",
  workable: "bg-[#E8F1FD] text-[#1D4E89]",
  recruitee: "bg-[#FCEFF4] text-[#8A1C4A]",
  weworkremotely: "bg-[#EEF4FF] text-[#2A3E7A]",
  workingnomads: "bg-[#E7F6F3] text-[#1F6B5C]",
  hnhiring: "bg-[#FFF0E5] text-[#B34700]",
};

const SOURCE_NAMES: Record<string, string> = {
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

export function SourceBadge({ source }: { source: string }) {
  const tone = SOURCE_TONES[source] ?? "bg-[#F2F4F7] text-body";
  return <span className={`inline-block px-2.5 py-0.5 rounded-full text-xs font-semibold ${tone}`}>{sourceName(source)}</span>;
}

const STATUS_TONES: Record<string, string> = {
  ok: "bg-[#E7F6EC] text-[#11692F]",
  running: "bg-brand-soft text-brand-dark",
  failed: "bg-[#FEF3F2] text-[#B42318]",
  never_run: "bg-[#F2F4F7] text-body",
};

const STATUS_LABELS: Record<string, string> = { ok: "OK", running: "Running", failed: "Failed", never_run: "Never run" };

export function StatusPill({ status }: { status: string }) {
  return (
    <span className={`inline-block px-2.5 py-0.5 rounded-full text-xs font-semibold ${STATUS_TONES[status] ?? STATUS_TONES.never_run}`}>
      {STATUS_LABELS[status] ?? status}
    </span>
  );
}

export function Chip({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "brand" }) {
  const cls = tone === "brand" ? "bg-brand-soft text-brand-dark" : "bg-[#F2F4F7] text-body";
  return <span className={`px-2.5 py-1 rounded-full text-xs font-semibold ${cls}`}>{children}</span>;
}

export function ErrorBox({ error }: { error: unknown }) {
  const message = error instanceof Error ? error.message : String(error);
  return (
    <div role="alert" className="p-4 rounded-lg bg-[#FEF3F2] border border-[#FECDCA] text-[#B42318] text-sm">
      Could not load data: {message}. Is the backend running on port 8000?
    </div>
  );
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return <p className="m-0 text-sm text-muted">{label}</p>;
}
