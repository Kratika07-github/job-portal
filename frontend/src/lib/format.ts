/** API times come from MongoDB as UTC without a zone ("2026-12-02T10:30:00"). Read those as UTC, not as local time. */
export function parseApiDate(iso: string): Date {
  return new Date(/T\d{2}:\d{2}/.test(iso) && !/(Z|[+-]\d{2}:?\d{2})$/i.test(iso) ? `${iso}Z` : iso);
}
export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = parseApiDate(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = parseApiDate(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export type SalaryPeriod = "hour" | "day" | "week" | "month" | "year" | null;

const PERIOD_SHORT: Record<string, string> = { hour: "/hr", day: "/day", week: "/wk", month: "/mo", year: "/yr" };
const PERIOD_LONG: Record<string, string> = { hour: "per hour", day: "per day", week: "per week", month: "per month", year: "per year" };

function compact(n: number): string {
  if (n >= 10_000) return `${Math.round(n / 1000)}k`;
  if (n >= 1000) return `${Number((n / 1000).toFixed(1))}k`;
  return String(Number(n.toFixed(2)));
}

/** Table format: "$13/hr", "$140k–$165k/yr", "CAD 80k–100k/yr", "$60k+/yr". Period shown only when the source gave it. */
export function formatSalary(min: number | null, max: number | null, currency: string | null, period: SalaryPeriod = null): string {
  if (min == null && max == null) return "—";
  const usd = !currency || currency === "USD";
  const money = (n: number, first: boolean) => (usd ? `$${compact(n)}` : first ? `${currency} ${compact(n)}` : compact(n));
  const suffix = period ? PERIOD_SHORT[period] ?? "" : "";

  if (min != null && max != null && min !== max) return `${money(min, true)}–${money(max, false)}${suffix}`;
  if (min != null && max != null) return `${money(min, true)}${suffix}`; // min === max: one number
  if (min != null) return `${money(min, true)}+${suffix}`;
  return `up to ${money(max as number, true)}${suffix}`;
}

/** Detail format: "USD 70,000 – 95,000 per year", or "… (period not given)". */
export function formatSalaryLong(min: number | null, max: number | null, currency: string | null, period: SalaryPeriod = null): string | null {
  if (min == null && max == null) return null;
  const cur = currency ?? "";
  const fmt = (n: number) => n.toLocaleString("en-US");
  const per = period ? PERIOD_LONG[period] : "(period not given)";
  let amount: string;
  if (min != null && max != null && min !== max) amount = `${fmt(min)} – ${fmt(max)}`;
  else if (min != null && max != null) amount = fmt(min);
  else if (min != null) amount = `${fmt(min)}+`;
  else amount = `up to ${fmt(max as number)}`;
  return `${cur} ${amount} ${per}`.trim();
}

export function locationText(location: string | null, countries: string | null): string {
  return location || countries || "— not given";
}

/** "Today", "Yesterday", "3 days ago", "2 weeks ago", or the date for older posts. */
export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "Date not given";
  const d = parseApiDate(iso);
  if (Number.isNaN(d.getTime())) return "Date not given";
  const hours = (Date.now() - d.getTime()) / 3_600_000;
  if (hours < 0) return formatDate(iso); // future date from a source: show the date, not "Just now"
  if (hours < 1) return "Just now";
  if (hours < 24) return `${Math.floor(hours)} hour${Math.floor(hours) === 1 ? "" : "s"} ago`;
  const days = Math.floor(hours / 24);
  if (days === 1) return "Yesterday";
  if (days < 14) return `${days} days ago`;
  if (days < 60) return `${Math.floor(days / 7)} weeks ago`;
  return formatDate(iso);
}

export const JOB_TYPE_LABELS: Record<string, string> = {
  full_time: "Full-time",
  contract: "Contract",
  contract_to_hire: "Contract-to-hire",
  part_time: "Part-time",
  internship: "Internship",
  none: "Not specified",
};

export const WORKPLACE_LABELS: Record<string, string> = { remote: "Remote", hybrid: "Hybrid", onsite: "On-site" };

/** Agent 2 role families, seniority levels and engagements in plain words. */
export const ROLE_FAMILY_LABELS: Record<string, string> = {
  salesforce: "Salesforce", servicenow: "ServiceNow", sap: "SAP", microsoft_dynamics_power: "Dynamics / Power Platform",
  enterprise_apps: "Enterprise apps (Oracle, Workday …)", data_engineering: "Data engineering",
  data_science_ai: "Data science / AI", devops_cloud: "DevOps / Cloud", qa_testing: "QA / Testing", security: "Security",
  software_engineering: "Software engineering", it_support_infra: "IT support / Infra", business_analysis: "Business analysis",
  project_delivery: "Project / Delivery", product_design: "Product / Design", tech_other: "Other tech",
};
export const SENIORITY_LABELS: Record<string, string> = {
  intern: "Intern", junior: "Junior", mid: "Mid level", senior: "Senior", lead: "Lead", manager: "Manager", executive: "Executive",
};
export const ENGAGEMENT_LABELS: Record<string, string> = {
  contract: "Contract", contract_to_hire: "Contract to hire", permanent: "Permanent", part_time: "Part time",
  internship: "Internship", freelance: "Freelance", seasonal: "Seasonal", temporary: "Temporary",
};
export const label = (map: Record<string, string>, key: string | null | undefined) =>
  key ? map[key] ?? key.replace(/_/g, " ") : "";

/** Agent 3 labels, in sales order, with the tag colours and a one-line meaning. */
export const ELIGIBILITY: Record<string, { cls: string; hint: string }> = {
  Eligible: { cls: "bg-success-soft text-success", hint: "Can be supplied from India: nothing in the post rules it out and it is confirmed." },
  Likely: { cls: "bg-teal-soft text-teal", hint: "No restriction; one side (location or engagement) is confirmed, the other is open." },
  Review: { cls: "bg-warning-soft text-warning", hint: "Mixed signals or regulated data: a person should read the post." },
  Unconfirmed: { cls: "bg-hover text-muted", hint: "Nothing confirms or rules out a team in India: ask the company." },
  "Location limited": { cls: "bg-orange-soft text-orange", hint: "The listing's fields point outside India, but nothing is written: ask, don't reject." },
  Restricted: { cls: "bg-danger-soft text-danger", hint: "The post says in writing that a team in India cannot do it." },
};

/** Filter choices: the labels plus "Eligible or Likely" (the sales list). */
export const ELIGIBILITY_FILTER_LABELS: Record<string, string> = {
  "Eligible,Likely": "Eligible or Likely",
  Eligible: "Eligible",
  Likely: "Likely",
  Review: "Review",
  Unconfirmed: "Unconfirmed",
  "Location limited": "Location limited",
  Restricted: "Restricted",
};
