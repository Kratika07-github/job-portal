// Types mirror backend/app/schemas.py

export type JobSummary = {
  id: number;
  source: string;
  title: string | null;
  company: string | null;
  location_raw: string | null;
  countries_allowed: string | null;
  country: string | null;
  employment_type: string | null;
  job_type: "full_time" | "contract" | "contract_to_hire" | "part_time" | "internship" | null;
  workplace_type: "remote" | "hybrid" | "onsite" | null;
  salary_min: number | null;
  salary_max: number | null;
  currency: string | null;
  salary_period: "hour" | "day" | "week" | "month" | "year" | null;
  posted_at: string | null;
  has_apply_email?: boolean; // the post gives an e-mail to send a resume to
  has_vendor_contact?: boolean; // the company is a vendor in the contact sheet
  intel?: JobTags | null; // Agent 2 labels (null while the job is not processed yet)
  eligibility?: string | null; // Agent 3 label (null while the job is not assessed yet)
};

/** Agent 2 (Job Intelligence) labels for a job card. */
export type JobTags = {
  role_family: string | null;
  is_tech: boolean | null;
  seniority: string | null;
  work_model: "remote" | "hybrid" | "onsite" | null;
  engagement: string | null;
  rate: string | null; // read from the description, e.g. "$70–80/hr"
  duplicates: number; // other postings of the same opening
  restricted: boolean;
};

export type LabelledLine = { key: string; label: string; evidence: string | null };

/** Agent 2's reading of one job; *_evidence = the line of the post the value comes from. */
export type JobInsights = {
  role_family: string | null;
  is_tech: boolean | null;
  seniority: string | null;
  seniority_evidence: string | null;
  work_model: string | null;
  work_model_evidence: string | null;
  engagement: string | null;
  engagement_evidence: string | null;
  experience_min: number | null;
  experience_max: number | null;
  duration: string | null;
  positions: number | null;
  skills_mandatory: string[];
  skills_preferred: string[];
  certifications: string[];
  rate: string | null;
  rate_evidence: string | null;
  restrictions: LabelledLine[];
  open_to: LabelledLine[];
  countries: string[];
  duplicates: { id: number; source: string; title: string | null; company: string | null; url: string | null }[];
  rules_version: string | null;
};

export type IntelFacets = {
  role_family: NameCount[];
  work_model: NameCount[];
  engagement: NameCount[];
  seniority: NameCount[];
  tech: number;
  eligibility?: NameCount[]; // Agent 3 labels with counts
};

export type EligibilityCheck = {
  name: string; // geography | engagement | legal
  status: string | null; // confirmed_yes | confirmed_no | unknown | conflicting_evidence | review
  lines: string[];
  notes: string[];
};

/** One answer a company gave about delivery from India, for a scope, until it expires. */
export type MemoryScope = "company" | "skill_area" | "jobs";
export type CompanyMemoryAnswer = {
  id: string | null;
  answer: "yes" | "no"; // yes = the company takes delivery from India
  scope: MemoryScope;
  role_family: string | null;
  job_ids: number[];
  requirement_id: number | null; // set when it came from a buyer-confirmed requirement
  source: "manual" | "requirement";
  note: string | null;
  by_user: number | null;
  at: string | null;
  expires_on: string | null;
  expired: boolean;
};

/** For one job: the answer that applies (or the expired one to ask about again; answer null = none covers it). */
export type CompanyMemory = {
  company: string | null;
  answer: "yes" | "no" | null;
  scope: MemoryScope | null;
  role_family: string | null;
  requirement_id: number | null;
  source: "manual" | "requirement" | null;
  note: string | null;
  at: string | null;
  by_user: number | null;
  expires_on: string | null;
  expired: boolean;
  applies: boolean; // valid and covers this job: it changed the label
  answers: CompanyMemoryAnswer[];
};

export type JobEligibility = {
  label: string;
  india_based: boolean;
  reasons: string[];
  question: string | null;
  checks: EligibilityCheck[];
  notes: string[];
  version: string | null;
  assessed_at: string | null;
  company_memory?: CompanyMemory | null; // what the company told us, applied to the label
};

export type JobDetail = JobSummary & {
  source_job_id: string;
  timezones: string | null;
  seniority: string | null;
  tags: string | null;
  description: string | null;
  job_url: string | null;
  apply_url: string | null;
  first_seen_at: string;
  last_seen_at: string;
  apply_emails?: string[]; // addresses the post gives for applying (empty for most jobs)
  insights?: JobInsights | null; // Agent 2 (null while the job is not processed yet)
  eligibility_detail?: JobEligibility | null; // Agent 3 (null while the job is not assessed yet)
};

export type JobList = {
  items: JobSummary[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
};

export type NameCount = { name: string; count: number };

export type Stats = {
  total_jobs: number;
  unique_companies: number;
  active_sources: number;
  cross_source_duplicates: number;
  last_sync_at: string | null;
  by_source: { source: string; display_name: string; count: number }[];
  completeness: { source: string; display_name: string; total: number; fields: Record<string, number> }[];
  top_locations: NameCount[];
  top_companies: NameCount[];
};

export type Source = {
  name: string;
  display_name: string;
  base_url: string;
  access_method: string;
  enabled: boolean;
  status: "never_run" | "running" | "ok" | "failed";
  last_sync_at: string | null;
  last_job_count: number | null;
  last_error: string | null;
  failure_count: number;
  priority: "high" | "normal" | "low";
  access_status: "approved" | "paused" | "blocked";
  last_new_jobs: number | null;
  schedule_hours: number | null;
  next_run_at: string | null;
};

export type SourceProblem = {
  source: string;
  display_name: string;
  level: "critical" | "warning" | "info";
  kind: string;
  message: string;
  since: string | null;
};

export type SourceHealth = {
  ok: boolean;
  counts: { critical: number; warning: number; info: number };
  problems: SourceProblem[];
};

export type SourcesResponse = { sync_running: boolean; sync_stopping?: boolean; scheduler_on: boolean; sources: Source[] };

export type AtsBoard = {
  id: number;
  provider: "greenhouse" | "lever" | "ashby" | "workday" | "smartrecruiters" | "oracle" | "eightfold" | "jibe" | "phenom" | "successfactors" | "radancy" | "careerpage" | "sitemap" | "workable_board" | "dayforce" | "cybercoders" | "healthcaresupport" | "adeccogroup" | "judge" | "avionte" | "amazon" | "gem" | "kpmg" | "techmahindra" | "gdkn" | "haley" | "apple" | "paylocity" | "atlassian" | "collabera" | "recruitee" | "personio" | "teamtailor" | "breezy" | "bamboohr" | "rippling";
  slug: string;
  company_name: string;
  board_name: string | null;
  status: "verified" | "unverified" | "empty" | "not_found";
  verify_reason: string | null;
  discovered_via: string;
  enabled: boolean;
  open_jobs: number | null;
  discovered_at: string;
  last_synced_at: string | null;
  last_checked_at: string | null;
};

export type AtsSummary = {
  companies_checked: number;
  companies_found: number;
  hit_rate: number;
  companies_left: number;
  boards_by_provider: Record<string, number>;
  boards_by_status: Record<string, number>;
  live_by_provider: Record<string, number>;
  live_open_jobs: number;
  seed_boards_checked: number;
};

export type Target = {
  id: number;
  ext_id: string | null;
  name: string;
  company_type: string | null;
  industry: string | null;
  priority: string | null;
  website: string | null;
  career_url: string | null;
  tech_domains: string | null;
  expertise: string | null;
  lists: string | null;
  ats_provider: string | null;
  ats_slug: string | null;
  board_company: string | null;
  ats_match: "confirmed" | "likely" | "possible" | "none";
  ats_note: string | null;
  jobs_total: number;
  jobs_7d: number;
  jobs_2d: number;
  last_posted_at: string | null;
  top_titles: string | null;
  job_sources: string | null;
  matched_at: string | null;
  career_ats: string | null;
  career_page: string | null;
  contacts?: number; // people in the vendor contact sheet
};

/** A person at a vendor. channel = how to reach first: work_email > personal_email > linkedin (null = phone only). */
export type VendorContact = {
  id: number;
  vendor: string;
  name: string | null;
  title: string | null;
  role: string | null;
  tech: string | null;
  location: string | null;
  priority: string | null;
  work_email: string | null;
  personal_email: string | null;
  phone: string | null;
  company_phone: string | null;
  linkedin_url: string | null;
  channel: "work_email" | "personal_email" | "linkedin" | null;
  tech_match: boolean;
  staffing?: boolean; // staffing firm: "Contact vendor"; end client / integrator / MSP: "Contact recruiter"
};

export type TargetSummary = {
  total: number;
  by_type: Record<string, number>;
  by_match: Record<string, number>;
  by_provider: Record<string, number>;
  hiring_7d: number;
  jobs_7d: number;
  matched_at: string | null;
};

export type TargetFilters = { q?: string; companyType?: string; priority?: string; match?: string; hiring?: boolean };

export type JobFilters = {
  q?: string;
  source?: string;
  location?: string;
  country?: string;
  hasSalary?: boolean;
  jobTypes?: string[]; // full_time, contract, ..., "none" = not specified
  postedDays?: number; // posted in the last N days
  remote?: boolean;
  applyEmail?: boolean; // only jobs whose post gives an e-mail to apply
  vendor?: boolean; // only jobs of companies in the contact sheet (vendors, end clients, integrators, MSPs)
  tech?: boolean; // Agent 2: only tech jobs
  roleFamilies?: string[]; // Agent 2 role families
  workModels?: string[]; // Agent 2, from the post: remote / hybrid / onsite
  engagements?: string[]; // Agent 2: contract, contract_to_hire, permanent, ...
  seniorities?: string[]; // Agent 2: junior, mid, senior, lead, ...
  eligibility?: string; // Agent 3, comma-separated labels ("Eligible,Likely")
  unique?: boolean; // one posting per opening (default on the server); false = every posting, copies included
  page: number;
  pageSize: number;
};

// Empty = same origin; Vite's dev proxy forwards /v1 to the backend.
const API_BASE = import.meta.env.VITE_API_URL ?? "";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** Fired when the API says the sign-in is missing or over: the app shows the sign-in page. */
export const SIGNED_OUT_EVENT = "jp:signed-out";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, { credentials: "include", ...init });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = String(body.detail);
    } catch {
      /* ignore non-JSON errors */
    }
    if (res.status === 401 && !path.startsWith("/v1/auth/")) window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

export type User = { id: number; email: string; name: string | null; is_admin?: boolean };

export type AdminUser = {
  id: number;
  email: string;
  name: string | null;
  is_admin: boolean;
  created_at: string;
  last_login_at: string | null;
  last_seen_at: string | null;
};

const postJson = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const fetchMe = () => request<User>("/v1/auth/me");
export const login = (email: string, password: string) => request<User>("/v1/auth/login", postJson({ email, password }));
export const signup = (email: string, password: string, name: string) =>
  request<User>("/v1/auth/signup", postJson({ email, password, name }));
export const logout = () => request<{ ok: boolean }>("/v1/auth/logout", { method: "POST" });
export const forgotPassword = (email: string) =>
  request<{ ok: boolean; message: string }>("/v1/auth/forgot-password", postJson({ email }));
export const resetPassword = (token: string, password: string) =>
  request<{ ok: boolean; message: string }>("/v1/auth/reset-password", postJson({ token, password }));
export const fetchAdminUsers = () => request<AdminUser[]>("/v1/admin/users");

export function fetchJobs(f: JobFilters): Promise<JobList> {
  const p = new URLSearchParams();
  if (f.q) p.set("q", f.q);
  if (f.source) p.set("source", f.source);
  if (f.location) p.set("location", f.location);
  if (f.country) p.set("country", f.country);
  if (f.hasSalary) p.set("has_salary", "true");
  if (f.jobTypes && f.jobTypes.length) p.set("job_type", f.jobTypes.join(","));
  if (f.postedDays) p.set("posted_within_days", String(f.postedDays));
  if (f.remote) p.set("remote", "true");
  if (f.applyEmail) p.set("apply_email", "true");
  if (f.vendor) p.set("vendor", "true");
  if (f.tech) p.set("tech", "true");
  if (f.roleFamilies?.length) p.set("role_family", f.roleFamilies.join(","));
  if (f.workModels?.length) p.set("work_model", f.workModels.join(","));
  if (f.engagements?.length) p.set("engagement", f.engagements.join(","));
  if (f.seniorities?.length) p.set("seniority", f.seniorities.join(","));
  if (f.unique === false) p.set("unique", "false");
  if (f.eligibility) p.set("eligibility", f.eligibility);
  p.set("page", String(f.page));
  p.set("page_size", String(f.pageSize));
  return request<JobList>(`/v1/jobs?${p.toString()}`);
}

export const fetchJobCountries = () => request<NameCount[]>("/v1/jobs/countries");
export const fetchJobTypes = () => request<NameCount[]>("/v1/jobs/job-types");
export const fetchIntelFacets = () => request<IntelFacets>("/v1/jobs/intel-facets");
export const fetchJob = (id: string | number) => request<JobDetail>(`/v1/jobs/${id}`);
/** Vendor contacts for a job, best first (empty when the job's company is not in the contact sheet). */
export const fetchJobVendorContacts = (id: string | number) =>
  request<VendorContact[]>(`/v1/jobs/${id}/vendor-contacts`);
export const fetchTargetContacts = (id: number) => request<VendorContact[]>(`/v1/targets/${id}/contacts`);
export const fetchStats = () => request<Stats>("/v1/stats");
export const fetchSources = () => request<SourcesResponse>("/v1/sources");
export const fetchSourceHealth = () => request<SourceHealth>("/v1/sources/health");
export const startSync = () => request<{ started: boolean; message: string }>("/v1/sources/sync", { method: "POST" });
/** Stop button: the source being fetched finishes and saves, the rest wait for the next fetch (admins). */
export const stopSync = () => request<{ started: boolean; message: string }>("/v1/sources/sync/stop", { method: "POST" });
export const fetchAtsSummary = () => request<AtsSummary>("/v1/ats/summary");
export const fetchAtsBoards = () => request<AtsBoard[]>("/v1/ats/boards?status=verified&limit=100");

export const fetchTargetSummary = () => request<TargetSummary>("/v1/targets/summary");
export function fetchTargets(f: TargetFilters): Promise<Target[]> {
  const p = new URLSearchParams();
  if (f.q) p.set("q", f.q);
  if (f.companyType) p.set("company_type", f.companyType);
  if (f.priority) p.set("priority", f.priority);
  if (f.match) p.set("match", f.match);
  if (f.hiring) p.set("hiring", "true");
  return request<Target[]>(`/v1/targets?${p.toString()}`);
}

// ---------------------------------------------------------------- admin notifications (the bell)

export type NotificationLevel = "info" | "warning" | "critical";

export type AppNotification = {
  id: number;
  at: string;
  kind: string;
  level: NotificationLevel;
  title: string;
  message: string;
  link: string | null; // a page of this site, e.g. "/sources"
  read: boolean;
};

export type NotificationList = {
  items: AppNotification[];
  unread: number;
  kinds: Record<string, string>; // kind -> label, for the mute list
  muted: string[];
};

export const fetchNotifications = () => request<NotificationList>("/v1/notifications?limit=30");
export const fetchUnreadCount = () => request<{ unread: number }>("/v1/notifications/unread-count");
export const markNotificationRead = (id: number) =>
  request<{ ok: boolean }>(`/v1/notifications/${id}/read`, { method: "POST" });
export const markAllNotificationsRead = () => request<{ ok: boolean }>("/v1/notifications/read-all", { method: "POST" });
export const setMutedNotifications = (kinds: string[]) =>
  request<{ muted: string[] }>("/v1/notifications/muted", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kinds }),
  });

// ---------------------------------------------------------------- Agent 2 weekly reports (admin page)

export type IntelHeadline = {
  work_model: number | null;
  engagement: number | null;
  is_tech: number | null;
  dedup_precision: number | null;
  new_skills: number | null;
  pay_formats: number | null;
  unknown_titles: number | null;
};

export type IntelReportRun = {
  id: number;
  at: string;
  week: string;
  trigger: string;
  seconds: number;
  rules_version: string;
  ok: boolean;
  headline: IntelHeadline;
  errors: Record<string, string>;
};

export type IntelReportPart = {
  summary: Record<string, unknown>;
  rows: Record<string, string>[];
  total: number;
  seconds: number;
};

export type IntelReportDetail = IntelReportRun & {
  reports: Record<string, IntelReportPart>;
  labels: Record<string, string>;
};

export const fetchIntelReports = () =>
  request<{ items: IntelReportRun[]; running: boolean; labels: Record<string, string> }>("/v1/intel-reports");
export const fetchIntelReport = (id: number) => request<IntelReportDetail>(`/v1/intel-reports/${id}`);
export const runIntelReports = () =>
  request<{ started: boolean; message: string }>("/v1/intel-reports/run", { method: "POST" });
export const intelReportCsvUrl = (id: number, report: string) => `${API_BASE}/v1/intel-reports/${id}/csv/${report}`;

// ---------------------------------------------------------------- Agent 4: hiring-demand opportunities

/** Agent 4 trigger lifecycle. Agent 4 itself sets detected / prioritized; people move it on from there. */
export type OpportunityStatus =
  | "detected"
  | "corroborated"
  | "prioritized"
  | "buyer_qualification"
  | "confirmed"
  | "rejected"
  | "nurture";

/** One company x skill area in the queue (GET /v1/opportunities). Score is out of score_max_now (100 with news on). */
export type Opportunity = {
  id: number;
  company: string | null;
  company_key: string;
  role_family: string;
  target_id: number | null; // on the Ziventra target list
  demand_kind: "own" | "client_demand"; // client_demand = a staffing firm hiring for its clients
  status: OpportunityStatus;
  score: number | null;
  score_max_now: number;
  h: number | null; // hiring strength
  f: number | null; // offshore fit (Agent 3)
  c: number | null; // source credibility + freshness
  p: number | null;
  r: number | null;
  f_provisional: boolean | null;
  signal_active: boolean | null;
  low_history: boolean;
  signal_kind: "volume" | "acceleration";
  signal_note: string | null;
  recent_openings: number | null; // new openings in the last 14 days
  velocity: number | null;
  excluded_reason: string | null;
  why: string | null;
  next_action: string | null;
  first_detected_at: string | null;
  last_scored_at: string | null;
  status_changed_at: string | null;
  outcome_stage: SalesStage | null; // furthest sales step of the current track (sales outcomes)
  outcome_at: string | null;
  // relationship (R, from our own records) and Trigger E "past client hiring again"
  signal_types: ("hiring_velocity" | "demand_recurrence")[];
  past_client: boolean;
  relationship: { r: number; level: RelationshipLevel | null; basis_on: string | null; said_no_on: string | null } | null;
  account_owner: number | null; // user who logged the newest sales step / requirement
  // P: project evidence from news (SEC 8-K, later contracts / press releases); corroborated = hiring + news
  project: {
    p: number;
    signals: { type: string; on: string; source: string | null; urls: string[]; headline?: string | null; points: number }[];
  } | null;
  corroborated: boolean;
  recurrence: { kind: RelationshipLevel; on: string; role_family: string | null }[];
};
export type RelationshipLevel =
  | "contact"
  | "contacted"
  | "reply"
  | "meeting"
  | "submitted"
  | "requirement"
  | "interview"
  | "offer"
  | "placed";

export type OpportunityList = { items: Opportunity[]; total: number; page: number; page_size: number; pages: number };

export type OpportunityDetail = Opportunity & {
  metrics: Record<string, unknown> | null;
  skills: { project: string; skills: string[] }[];
  signal_types: string[];
  history_start: string | null;
  company_type: string | null;
  signals: {
    type: string;
    observed_on: string | null;
    metrics: Record<string, unknown> | null;
    source?: string | null; // "sec_edgar" / "usaspending" = company news (Agent 4 news); else hiring velocity
    evidence?: { accessions?: string[]; urls?: string[] } | null;
  }[];
  status_history: { from: string | null; to: string; by_user: number | null; at: string | null; note: string | null }[];
};

export type OpportunityEvidence = {
  id: number;
  company: string | null;
  role_family: string;
  since: string;
  openings: {
    cluster_key: string;
    first_seen_on: string | null;
    last_seen_on: string | null;
    posting_count: number | null;
    sources: string[];
    offshore_class: string | null;
    title: string | null;
    url: string | null; // original posting (stored by Agent 4): still opens after the job is cleaned up here
    jobs: { id: number; title: string | null; source: string; url: string | null }[];
  }[];
};

export type DemandVelocity = {
  company_key: string;
  role_family: string;
  days: number;
  history_start: string | null;
  series: { day: string; new_openings: number; open_openings: number; postings: number }[];
};

export type DemandStats = {
  coverage_pct: number | null;
  ledger_openings: number;
  companies: number;
  companies_on_target_list: number;
  snapshot_first_day: string | null;
  snapshot_last_day: string | null;
  snapshot_days: number;
  last_recorded_day: string | null;
  triggers_by_status: Record<string, number>;
  triggers_excluded: number;
  last_signal_day: string | null;
};

export type OpportunityFilters = {
  status?: string; // "" = all open statuses
  roleFamily?: string;
  company?: string;
  minScore?: number;
  includeExcluded?: boolean;
  salesStage?: string; // "" | none | in_progress | placed | lost
  relationship?: string; // "" | any | past_client
  clientType?: string; // "" | own | client_demand
  trigger?: string; // "" | hiring_velocity | demand_recurrence
  source?: string;
  freshDays?: number;
  offshore?: string; // "" | fits | eligible
  minOpenings?: number;
  owner?: number;
  country?: string;
  page: number;
  pageSize: number;
};

export function fetchOpportunities(f: OpportunityFilters): Promise<OpportunityList> {
  const p = new URLSearchParams();
  if (f.status) p.set("status", f.status);
  if (f.roleFamily) p.set("role_family", f.roleFamily);
  if (f.company) p.set("company", f.company);
  if (f.minScore) p.set("min_score", String(f.minScore));
  if (f.includeExcluded) p.set("include_excluded", "true");
  if (f.salesStage) p.set("sales_stage", f.salesStage);
  if (f.relationship) p.set("relationship", f.relationship);
  if (f.clientType) p.set("client_type", f.clientType);
  if (f.trigger) p.set("trigger", f.trigger);
  if (f.source) p.set("source", f.source);
  if (f.freshDays) p.set("fresh_days", String(f.freshDays));
  if (f.offshore) p.set("offshore", f.offshore);
  if (f.minOpenings) p.set("min_openings", String(f.minOpenings));
  if (f.owner != null) p.set("owner", String(f.owner));
  if (f.country) p.set("country", f.country);
  p.set("page", String(f.page));
  p.set("page_size", String(f.pageSize));
  return request<OpportunityList>(`/v1/opportunities?${p.toString()}`);
}
export const fetchOpportunity = (id: number) => request<OpportunityDetail>(`/v1/opportunities/${id}`);
export const fetchOpportunityOwners = () =>
  request<{ id: number; name: string; opportunities: number }[]>("/v1/opportunities/owners");

// ---------------------------------------------------------------- Command Center (plan section 9)

export type CommandCenter = {
  days: number;
  since: string;
  today: string;
  filters: { role_family: string | null; country: string | null; source: string | null; offshore: string | null };
  market_signals: number; // postings behind the openings (every board / repost)
  unique_openings: number;
  offshore_fits: number; // Agent 3 Eligible + Likely
  offshore_eligible: number;
  offshore_classes: Record<string, number>;
  fit_rate_pct: number | null;
  country_known_pct: number | null; // country is stored since 2 Dec
  by_role_family: { role_family: string; openings: number; offshore_fits: number; eligible: number; confirmed_positions: number }[];
  by_country: { country: string; openings: number; offshore_fits: number }[];
  buyer_confirmed: { requirements: number; positions_known: number; positions_unknown: number };
  opportunities: { open: number; prioritized: number; past_clients: number };
  queue: Opportunity[];
  facets: { countries: string[]; sources: string[] };
};
/** Agent 5: offers this month vs the target, and the open buyer-confirmed pipeline (p x q per requirement). */
export type PipelineItem = {
  requirement_id: number;
  company: string;
  title: string;
  role_family: string | null;
  status: string;
  stage: "confirmed" | "submitted" | "interview";
  q: number; // positions still open (1 = planning estimate when positions_estimated)
  positions_estimated: boolean;
  offers_made: number;
  p: number;
  expected: number;
  stale: boolean;
  last_activity: string;
  days_since_confirmed: number;
};
export type PipelineGap = {
  month: string;
  today: string;
  days_left: number;
  target: number;
  achieved: number;
  expected_from_pipeline: number;
  range: [number, number];
  forecast: number;
  gap: number;
  openings_needed: number;
  p_new_opening: number;
  calibration: { resolved_requirements: number; state: "assumptions" | "learning"; note: string };
  probabilities: Record<"confirmed" | "submitted" | "interview", { p: number; prior: number; resolved: number; offered: number }>;
  pipeline: PipelineItem[];
  positions_open: number;
  positions_estimated: number;
  recommendations: { kind: string; count: number; title: string; detail: string; link: string }[];
  timing_note: string;
};
/** Agents health (admins): the five agents' checks; status = the worst check (info / off do not count). */
export type HealthLevel = "ok" | "warning" | "critical" | "info" | "off";
export type AgentsHealth = {
  status: HealthLevel;
  checked_at: string;
  agents: {
    agent: string;
    name: string;
    status: HealthLevel;
    summary: string;
    checks: { label: string; value: string; level: HealthLevel; note: string | null }[];
    runs?: AgentRun[];
  }[];
};
/** One real run of an agent's step (Agent Run trace; quiet "not due" runs are not recorded). */
export type AgentRun = {
  agent: string;
  step: string;
  status: "ok" | "failed" | "partial" | "stopped";
  started_at: string;
  finished_at: string | null;
  seconds: number;
  summary: Record<string, number | string | boolean>;
  error: string | null;
};
export const fetchAgentsHealth = () => request<AgentsHealth>("/v1/agents/health");

/** Audit log (admins): who changed what, when; newest first. */
export type AuditEntry = {
  id: number;
  at: string;
  action: string;
  user_id: number | null;
  user_email: string | null;
  user_name: string | null;
  entity_type: string | null;
  entity_id: string | null;
  changes: Record<string, [unknown, unknown]> | null;
  note: string | null;
};
export type AuditPage = { items: AuditEntry[]; total: number; page: number; page_size: number; pages: number; actions: string[] };
export function fetchAudit(f: { action?: string; entityType?: string; entityId?: string; page: number }): Promise<AuditPage> {
  const p = new URLSearchParams({ page: String(f.page), page_size: "50" });
  if (f.action) p.set("action", f.action);
  if (f.entityType) p.set("entity_type", f.entityType);
  if (f.entityId) p.set("entity_id", f.entityId);
  return request<AuditPage>(`/v1/admin/audit?${p.toString()}`);
}

/** Company entity resolution (admins): one company under different names. */
export type CompanySuggestion = {
  id: string;
  a: string;
  b: string;
  a_name: string;
  b_name: string;
  a_jobs: number;
  b_jobs: number;
  why: string;
  evidence: { domains?: string[]; boards?: string[] };
};
export type CompanyAlias = {
  key: string;
  to: string;
  to_name: string;
  how: "admin" | "auto:domain" | "auto:board" | string;
  evidence: { domains?: string[]; boards?: string[] };
  by_user: number | null;
  at: string | null;
};
export const fetchCompanySuggestions = () => request<CompanySuggestion[]>("/v1/admin/companies/suggestions");
export const fetchCompanyAliases = () => request<CompanyAlias[]>("/v1/admin/companies/aliases");
export const searchCompanies = (q: string) =>
  request<{ key: string; name: string }[]>(`/v1/admin/companies/search?q=${encodeURIComponent(q)}`);
export type MergeSide = { key: string; name: string; openings: number; opportunities: number; requirements: number; sales_steps: number; answers: number };
export type MergePreview = {
  from: MergeSide;
  to: MergeSide;
  same_openings: number; // openings both names posted: they become one
  joined_opportunities: { role_family: string; status: string }[]; // same skill area: the two become one
  already_same: boolean;
};
export const previewCompanyMerge = (fromKey: string, toKey: string) =>
  request<MergePreview>(`/v1/admin/companies/preview?from_key=${encodeURIComponent(fromKey)}&to_key=${encodeURIComponent(toKey)}`);
export const mergeCompanies = (fromKey: string, toKey: string) =>
  request<{ merged: boolean; from: string; to: string }>("/v1/admin/companies/merge", postJson({ from_key: fromKey, to_key: toKey }));
export const separateCompanies = (key: string, other: string | null) =>
  request<{ separated: boolean }>("/v1/admin/companies/separate", postJson({ key, other }));
export const scanCompanies = () =>
  request<{ scan: { companies: number; auto_merged: number; suggestions: number } }>("/v1/admin/companies/scan", { method: "POST" });

/** Quality gates (admins; plan section 10): the automatic ones measured, the labelled ones waiting. */
export type QualityGate = {
  key: string;
  title: string;
  value: number | null;
  target: number | null;
  unit: string;
  status: "pass" | "fail" | "info" | "needs_labels";
  detail: Record<string, unknown>;
  sample: number | null;
  how: string | null;
};
export type QualityReport = { id: number; at: string; sample: number; gates: QualityGate[]; passed: number; failed: number; needs_labels: number };
export const fetchQuality = () => request<{ report: QualityReport | null }>("/v1/admin/quality");
export const runQuality = () => request<{ report: QualityReport }>("/v1/admin/quality/run", { method: "POST" });

export const fetchPipelineGap = () => request<PipelineGap>("/v1/forecast/pipeline-gap");

/** Demand Opportunity Matrix (plan 5.1): per segment openings, fits and (skill area / client type only) sales. */
export type SegmentDim = "role_family" | "country" | "client_type" | "engagement";
export type SegmentRow = {
  segment: Partial<Record<SegmentDim, string>>;
  openings: number;
  offshore_fits: number;
  eligible: number;
  accounts: number;
  accounts_with_fits: number;
  fit_rate: number | null;
  contacted?: number;
  replied?: number;
  requirements?: number;
  offers?: number;
  response_rate?: number | null; // null = fewer than notes.min_n to show a rate
  requirement_rate?: number | null;
  offer_rate?: number | null;
};
export type Segments = {
  days: number;
  since: string;
  by: SegmentDim[];
  sales_by_ok: boolean;
  rows: SegmentRow[];
  totals: { openings: number; offshore_fits: number; eligible: number; requirements: number; offers: number; fit_rate: number | null };
  client_types: Record<string, string>;
  notes: { client_type_known_pct: number | null; engagement_known_pct: number | null; country_known_pct: number | null; min_n: number };
};
export const fetchSegments = (days: number, by: SegmentDim[]) =>
  request<Segments>(`/v1/command-center/segments?days=${days}&by=${encodeURIComponent(by.join(","))}`);

export type CommandCenterFilters = { days: number; roleFamily?: string; country?: string; source?: string; offshore?: string };
export function fetchCommandCenter(f: CommandCenterFilters): Promise<CommandCenter> {
  const p = new URLSearchParams({ days: String(f.days) });
  if (f.roleFamily) p.set("role_family", f.roleFamily);
  if (f.country) p.set("country", f.country);
  if (f.source) p.set("source", f.source);
  if (f.offshore) p.set("offshore", f.offshore);
  return request<CommandCenter>(`/v1/command-center?${p.toString()}`);
}
export const fetchOpportunityEvidence = (id: number) =>
  request<OpportunityEvidence>(`/v1/opportunities/${id}/evidence`);
export const changeOpportunityStatus = (id: number, status: OpportunityStatus, note: string) =>
  request<Opportunity>(`/v1/opportunities/${id}/status`, postJson({ status, note: note || null }));
export const fetchDemandVelocity = (companyKey: string, roleFamily: string, days = 60) =>
  request<DemandVelocity>(
    `/v1/demand/velocity?company_key=${encodeURIComponent(companyKey)}&role_family=${encodeURIComponent(roleFamily)}&days=${days}`,
  );
export const fetchDemandStats = () => request<DemandStats>("/v1/demand/stats");

// ---------------------------------------------------------------- sales outcomes (steps on an opportunity)

export type SalesStage = "contacted" | "reply" | "meeting" | "submitted" | "interview" | "offer" | "placed" | "lost";
export type SalesChannel = "email" | "linkedin" | "phone" | "vendor_portal" | "referral" | "other";
export type LostReason =
  | "no_reply"
  | "no_offshore"
  | "rate"
  | "filled_elsewhere"
  | "on_hold"
  | "not_a_fit"
  | "no_candidate"
  | "other";

/** One sales step (append-only: a correction is a new step with a note). */
export type Outcome = {
  id: number;
  trigger_id: number | null;
  company_key: string;
  company: string | null;
  role_family: string | null;
  stage: SalesStage;
  happened_on: string;
  channel?: SalesChannel;
  contact_id?: number;
  requirement_id?: number; // a step on a buyer-confirmed requirement
  job_ids?: number[];
  candidates?: number; // profiles sent: a count, never names
  rate?: { amount: number; currency: string; unit: "hour" | "day" | "week" | "month" | "year" };
  lost_reason?: LostReason;
  note?: string;
  signal: { score: number | null; status: string | null } | null; // the opportunity's score when it happened
  by_user: number | null;
  at: string;
};

export type OutcomeIn = {
  stage: SalesStage;
  happened_on?: string;
  channel?: SalesChannel;
  contact_id?: number;
  requirement_id?: number;
  job_ids?: number[];
  candidates?: number;
  rate?: { amount: number; currency: string; unit: "hour" | "day" | "week" | "month" | "year" };
  lost_reason?: LostReason;
  note?: string;
};

export const fetchOpportunityOutcomes = (id: number) =>
  request<{ id: number; outcome_stage: SalesStage | null; items: Outcome[] }>(`/v1/opportunities/${id}/outcomes`);
/** suggest_status = "buyer_qualification" after a first contact: the page offers it, nothing changes on its own. */
export const addOpportunityOutcome = (id: number, body: OutcomeIn) =>
  request<Outcome & { suggest_status: OpportunityStatus | null }>(`/v1/opportunities/${id}/outcomes`, postJson(body));
export const fetchOpportunityContacts = (id: number) => request<VendorContact[]>(`/v1/opportunities/${id}/contacts`);

export type OutcomeSummary = {
  by_stage: Record<SalesStage, number>;
  by_role_family: Record<string, Partial<Record<SalesStage, number>>>;
  by_month: Record<string, Partial<Record<SalesStage, number>>>;
  lost_reasons: Record<string, number>;
};
export const fetchOutcomeSummary = () => request<OutcomeSummary>("/v1/outcomes/summary");
/** Admin only: every sales step as CSV (a link, so the browser downloads it with the sign-in cookie). */
export const outcomesCsvUrl = () => `${API_BASE}/v1/outcomes/export.csv`;

// ---------------------------------------------------------------- confirmed requirements (what a buyer told us)

/** pending_review until an admin confirms; confirmed / sourcing / submitted / on_hold count as buyer-confirmed. */
export type RequirementStatus =
  | "pending_review"
  | "confirmed"
  | "sourcing"
  | "submitted"
  | "on_hold"
  | "filled"
  | "cancelled"
  | "rejected";
export type BuyerAnswer = "yes" | "no" | "unknown";
export type EngagementModel =
  | "offshore_subcontract"
  | "staff_augmentation"
  | "contract"
  | "contract_to_hire"
  | "fixed_scope_project"
  | "permanent_placement"
  | "other";
export type RequirementChannel = "email" | "linkedin" | "phone" | "vendor_portal" | "meeting" | "referral" | "other";
type Rate = { amount: number; currency: string; unit: "hour" | "day" | "week" | "month" | "year" };

/** The buyer's facts: what was not said stays null / "unknown" (positions null = not given, never 1). */
export type RequirementFacts = {
  title?: string;
  role_family?: string | null;
  skills_mandatory?: string[];
  skills_preferred?: string[];
  other_skills?: string[];
  positions?: number | null;
  engagement_model?: EngagementModel | null;
  india_delivery?: BuyerAnswer;
  vendor_accepted?: BuyerAnswer;
  rate?: Rate | null;
  start_date?: string | null;
  duration_months?: number | null;
  delivery_note?: string | null;
  buyer_contact_id?: number | null;
  buyer_name?: string | null;
  buyer_role?: string | null;
  confirmed_via?: RequirementChannel | null;
  buyer_said_on?: string | null;
  job_ids?: number[];
  note?: string | null;
};
export type RequirementIn = RequirementFacts & {
  title: string;
  trigger_id?: number;
  company?: string;
  company_key?: string;
};

export type Requirement = Required<Omit<RequirementFacts, "rate">> & {
  id: number;
  rate: Rate | null;
  company_key: string;
  company: string;
  trigger_id: number | null;
  status: RequirementStatus;
  created_by: number | null;
  created_at: string;
  updated_at: string | null;
  confirmed_by: number | null;
  confirmed_at: string | null;
  status_changed_at: string | null;
  counts_as_confirmed: boolean;
  confirm_blocker: string | null; // why an admin cannot confirm it yet (pending only)
  signal: { score: number | null; status: string | null } | null;
};
export type RequirementDetail = Requirement & {
  history: { action: string; by_user: number | null; at: string | null; from?: string; to?: string; note?: string; fields?: string[] }[];
  buyer_contact: { id: number; name: string | null; title: string | null; role: string | null; vendor: string | null } | null;
  outcomes: Outcome[];
  allowed_steps: RequirementStatus[];
};
export type RequirementList = { items: Requirement[]; total: number; page: number; page_size: number; pages: number };
export type RequirementSummary = {
  by_status: Record<RequirementStatus, number>;
  pending_review: number;
  buyer_confirmed: { requirements: number; positions_known: number; positions_unknown: number };
  filled: { requirements: number; positions: number };
  by_role_family: Record<string, { requirements: number; positions_known: number }>;
  confirmed_by_month: Record<string, number>;
  confirmed_this_month: number;
};
export type SkillOption = { id: string; label: string; platform: string; spec: string | null; synonyms: string[] };

export type RequirementFilters = {
  status?: string; // "" = all, "open", "active" or one status
  roleFamily?: string;
  company?: string;
  triggerId?: number;
  page: number;
  pageSize: number;
};
export function fetchRequirements(f: RequirementFilters): Promise<RequirementList> {
  const p = new URLSearchParams();
  if (f.status) p.set("status", f.status);
  if (f.roleFamily) p.set("role_family", f.roleFamily);
  if (f.company) p.set("company", f.company);
  if (f.triggerId != null) p.set("trigger_id", String(f.triggerId));
  p.set("page", String(f.page));
  p.set("page_size", String(f.pageSize));
  return request<RequirementList>(`/v1/requirements?${p.toString()}`);
}
export const fetchRequirement = (id: number) => request<RequirementDetail>(`/v1/requirements/${id}`);
export const fetchRequirementSummary = () => request<RequirementSummary>("/v1/requirements/summary");
export const fetchSkillOptions = () => request<SkillOption[]>("/v1/requirements/skill-options");
export const addRequirement = (body: RequirementIn) => request<Requirement>("/v1/requirements", postJson(body));
export const editRequirement = (id: number, body: RequirementFacts) =>
  request<Requirement>(`/v1/requirements/${id}`, { ...postJson(body), method: "PATCH" });
/** suggest_trigger_status = "confirmed" after a confirm when the opportunity is being qualified: the page asks. */
export const changeRequirementStatus = (id: number, status: RequirementStatus, note: string) =>
  request<Requirement & { suggest_trigger_status: OpportunityStatus | null }>(
    `/v1/requirements/${id}/status`,
    postJson({ status, note: note || null }),
  );

// ---------------------------------------------------------------- Agent 5: demand outlook (read only)

export type OutlookWeekHealth = {
  week: string; // Monday, YYYY-MM-DD
  recorded_days: number;
  min_coverage: number | null;
  rules_changed: boolean;
  ok: boolean; // a week with gaps, low coverage or a rules change is shown but never counted
  note: string | null;
};

export type OutlookFamily = {
  role_family: string;
  label: string;
  weeks: { week: string; new_openings: number | null; raw_new_openings: number; ok: boolean; avg4: number | null }[];
  direction: { recent: number; before: number; change_pct: number | null; label: "up" | "down" | "flat" } | null;
};

export type OutlookTrends = {
  weeks: OutlookWeekHealth[];
  families: OutlookFamily[];
  history_days: number;
  needed_days: number;
  enough_history: boolean;
  note: string | null;
};

export type TimeToFillRow = {
  closed: number;
  companies?: number; // how many companies the closings come from
  enough: boolean;
  median_days: number | null;
  p75_days: number | null;
  reach_out_days: number | null; // reach out within N days to catch 3 of 4 openings
  note: string | null;
};

export type TimeToFill = {
  window_days: number;
  min_sample: number;
  all_tech: TimeToFillRow;
  families: (TimeToFillRow & { role_family: string; label: string })[];
  note: string | null;
  sources_note?: string;
};

export type OutlookForecast = {
  status: "collecting" | "held_back" | "live";
  note: string | null; // why it is not shown yet
  week: string | null; // the Monday it was made
  ready_weeks: number;
  needed_weeks: number;
  horizon_weeks?: number;
  covers?: string[]; // the 4 weeks it is about (Mondays)
  backtest?: { points: number; mae_forecast: number | null; mae_plain: number | null; inside_pct: number | null } | null;
  families: { role_family: string; label: string; total: number; low: number; high: number; weekly: number; last4: number }[];
};

export const fetchOutlookTrends = (weeks = 12) => request<OutlookTrends>(`/v1/outlook/trends?weeks=${weeks}`);
export const fetchOutlookForecast = () => request<OutlookForecast>("/v1/outlook/forecast");
export const fetchTimeToFill = () => request<TimeToFill>("/v1/outlook/time-to-fill");

/** Agent 3 eligibility memory: what this job's company told us about delivery from India (null = forget), for the
 * whole company, this job's skill area or this job only. */
export type AnswerScope = "company" | "skill_area" | "job";
export const setCompanyEligibility = (jobId: number, answer: "yes" | "no" | null, note: string, scope: AnswerScope = "company") =>
  request<{ company_memory: CompanyMemory | null; jobs: number; changed: number }>(
    `/v1/jobs/${jobId}/company-eligibility`,
    postJson({ answer, note: note || null, scope }),
  );

// ---- Existing backend endpoints the redesign now uses (no backend change) ----

export type EventCounts = {
  counts: { "job.discovered": number; "job.changed": number; "source.sync.completed": number };
  events: { id: number; event_type: string; source: string | null; job_id: number | null; company: string | null; created_at: string | null }[];
};
/** GET /v1/events: job and sync events in the last N hours (signed in). */
export const fetchEvents = (sinceHours = 24, limit = 20) =>
  request<EventCounts>(`/v1/events?since_hours=${sinceHours}&limit=${limit}`);

export type IntelStats = {
  rules_version: string;
  total_jobs: number;
  with_intel: number;
  coverage_pct: number;
  on_current_rules: number;
  with_restriction: number;
  postings_with_company_and_title: number;
  unique_openings: number;
  last_processed_at: string | null;
};
/** GET /v1/intel/stats: Agent 2 coverage (signed in). */
export const fetchIntelStats = () => request<IntelStats>("/v1/intel/stats");

/** GET /v1/outcomes?company_key=…: every sales step logged for one company (signed in). */
export const fetchCompanyOutcomes = (companyKey: string) =>
  request<{ company_key: string; items: Outcome[] }>(`/v1/outcomes?company_key=${encodeURIComponent(companyKey)}`);

/** PATCH /v1/sources/{name}: change a source's priority or access (admins). */
export const updateSource = (name: string, body: { priority?: Source["priority"]; access_status?: Source["access_status"] }) =>
  request<Source>(`/v1/sources/${encodeURIComponent(name)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

/** GET /v1/outlook/accuracy: past forecasts against what happened (admins). Shape kept loose on purpose. */
export const fetchForecastAccuracy = () => request<unknown>("/v1/outlook/accuracy");

/** POST /v1/sources: add one company ATS board (admins). The backend checks it first; 400/409 explain why not. */
export const addAtsBoard = (provider: string, slug: string, companyName: string) =>
  request<{ provider: string; slug: string; open_jobs: number | null; status: string; enabled: boolean }>("/v1/sources", postJson({ provider, slug, company_name: companyName || null }));

// ---------------------------------------------------------------- Reports page (app/reports.py, 4 Dec)
export type ReportKind = "daily" | "weekly";
export type Change = { before: number; change_pct: number | null };
export type ReportFamily = { role_family: string; openings: number; fits: number } & Change;
export type SectionError = { error: string };
export type ReportMarket = {
  compared?: boolean;
  openings: number; openings_before: number; change_pct: number | null; postings: number;
  fits: number; fits_before: number; fits_change_pct: number | null; fit_rate_pct: number | null;
  families: ReportFamily[]; rising: ReportFamily[]; falling: ReportFamily[];
  companies: { company: string; openings: number; fits: number; new: boolean }[];
  companies_hiring: number; new_companies: number; new_company_names: string[];
  countries: { country: string; openings: number }[];
  engagement: Record<string, number>; engagement_known_pct: number | null;
};
export type ReportOffshore = {
  classes: ({ label: string; openings: number } & Change)[];
  fits: number; fit_rate_pct: number | null; unclear: number;
  blockers: { reason: string; jobs: number }[];
  questions: { question: string; jobs: number }[];
  ask_companies: { company: string; unclear_openings: number }[];
};
export type ReportSales = {
  steps: { stage: string; count: number; before: number }[];
  steps_total: number; steps_total_before: number;
  new_opportunities: number; new_opportunities_before: number; new_prioritized: number;
  top_new: { id: number; company: string; role_family: string; score: number; why: string | null }[];
  stuck?: number;
  stuck_top?: { id: number; company: string; role_family: string; days: number | null }[];
  reply_by_score?: { band: string; contacted: number; replied: number; reply_rate_pct: number | null }[];
};
export type ReportForecast = {
  status: string | null; note: string | null; week: string | null;
  families: { role_family?: string; total?: number; [k: string]: unknown }[];
  offers?: {
    month?: string; target?: number; achieved?: number; forecast?: number; gap?: number; openings_needed?: number;
    days_left?: number; note?: string | null; recommendations?: string[]; error?: string;
  };
};
export type ReportQuality = {
  gates?: { title: string; value: number | null; target: number | null; unit: string; status: string }[];
  passed?: number; failed?: number; needs_labels?: number; measured_at?: string | null;
  agent2?: Record<string, number | null>; agent2_at?: string | null;
  descriptions?: { jobs: number; missing: number; missing_pct: number | null;
    sources: { source: string; missing: number; of: number; pct: number }[] } | SectionError;
  source_problems?: { source: string; level: string; kind: string | null; message: string }[];
};
export type AnalysisReport = {
  id: string; kind: ReportKind; at: string; live?: boolean;
  period: { start: string; end: string; prev_start: string; prev_end: string };
  highlights: string[]; attention: string[];
  market: ReportMarket | SectionError; offshore: ReportOffshore | SectionError; sales: ReportSales | SectionError;
  forecast?: ReportForecast | SectionError; quality?: ReportQuality | SectionError;
};
export type ReportResponse = { kind: ReportKind; report: AnalysisReport | null; history: { id: string; start: string; end: string; at?: string }[] };
// No id: the live report (built now, kept 5 min; refresh builds it again). id: a saved copy.
export const fetchReport = (kind: ReportKind, id?: string, refresh = false) =>
  request<ReportResponse>(`/v1/admin/reports?kind=${kind}${id ? `&id=${encodeURIComponent(id)}` : ""}${refresh ? "&refresh=true" : ""}`);
export const runReport = (kind: ReportKind) => request<ReportResponse>("/v1/admin/reports/run", postJson({ kind }));
