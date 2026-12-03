import type { BuyerAnswer, EngagementModel, RelationshipLevel, RequirementChannel, RequirementStatus } from "../api";
import type { Tone } from "../components/kit";

/** India-eligibility labels (Agent 3), best to worst, with their badge tone and chart colour. */
export const ELIGIBILITY_ORDER = ["Eligible", "Likely", "Review", "Unconfirmed", "Location limited", "Restricted"] as const;

const TONE: Record<string, Tone> = {
  Eligible: "success",
  Likely: "teal",
  Review: "warning",
  Unconfirmed: "neutral",
  "Location limited": "orange",
  Restricted: "danger",
};
export const ELIGIBILITY_COLOR: Record<string, string> = {
  Eligible: "#1D6B42",
  Likely: "#0F6B63",
  Review: "#d9a23a",
  Unconfirmed: "#CFC7BD",
  "Location limited": "#E8875A",
  Restricted: "#d64545",
};
export const eligibilityTone = (label: string | null | undefined): Tone => (label ? TONE[label] ?? "neutral" : "neutral");

/** Opportunity statuses (Agent 4) in pipeline order with plain-language names and tones. */
export const OPP_STATUS: Record<string, { label: string; tone: Tone }> = {
  detected: { label: "Detected", tone: "neutral" },
  corroborated: { label: "Corroborated", tone: "info" },
  prioritized: { label: "Prioritized", tone: "brand" },
  buyer_qualification: { label: "Qualifying", tone: "warning" },
  nurture: { label: "Nurture", tone: "teal" },
  confirmed: { label: "Confirmed", tone: "success" },
  rejected: { label: "Rejected", tone: "danger" },
};

/* ---- Requirements, Command Center and Companies pages (Kratika) ---- */

// Labels shared by the Opportunities and Requirements pages.

export const FAMILY_LABELS: Record<string, string> = {
  salesforce: "Salesforce",
  servicenow: "ServiceNow",
  sap: "SAP",
  microsoft_dynamics_power: "Dynamics / Power Platform",
  enterprise_apps: "Enterprise apps",
  data_engineering: "Data engineering",
  data_science_ai: "Data science / AI",
  devops_cloud: "DevOps / cloud",
  qa_testing: "QA / testing",
  security: "Security",
  software_engineering: "Software engineering",
  it_support_infra: "IT support / infra",
};
export const familyLabel = (f: string) => FAMILY_LABELS[f] ?? f.replace(/_/g, " ");

export const REQUIREMENT_STATUS_LABELS: Record<RequirementStatus, string> = {
  pending_review: "Waiting for admin review",
  confirmed: "Confirmed",
  sourcing: "Sourcing candidates",
  submitted: "Profiles submitted",
  on_hold: "On hold",
  filled: "Filled",
  cancelled: "Cancelled",
  rejected: "Rejected",
};
export const REQUIREMENT_STATUS_TONES: Record<RequirementStatus, string> = {
  pending_review: "bg-warning-soft text-warning",
  confirmed: "bg-success-soft text-success",
  sourcing: "bg-brand-soft text-brand-dark",
  submitted: "bg-info-soft text-info",
  on_hold: "bg-line-soft text-body",
  filled: "bg-success-soft text-success",
  cancelled: "bg-line-soft text-muted",
  rejected: "bg-danger-soft text-danger",
};
/** Button text for a status step. */
export const REQUIREMENT_ACTIONS: Record<RequirementStatus, string> = {
  pending_review: "",
  confirmed: "Confirm",
  sourcing: "Start sourcing",
  submitted: "Profiles submitted",
  on_hold: "Put on hold",
  filled: "Mark filled",
  cancelled: "Cancel",
  rejected: "Reject",
};

export const ANSWER_LABELS: Record<BuyerAnswer, string> = { yes: "Yes", no: "No", unknown: "Not asked / not said" };

export const ENGAGEMENT_LABELS: Record<EngagementModel, string> = {
  offshore_subcontract: "Offshore subcontract",
  staff_augmentation: "Staff augmentation",
  contract: "Contract",
  contract_to_hire: "Contract to hire",
  fixed_scope_project: "Fixed-scope project",
  permanent_placement: "Permanent placement",
  other: "Other",
};

export const REQUIREMENT_CHANNEL_LABELS: Record<RequirementChannel, string> = {
  email: "Email",
  linkedin: "LinkedIn",
  phone: "Phone",
  vendor_portal: "Vendor portal",
  meeting: "Meeting",
  referral: "Referral",
  other: "Other",
};

/** What we already have with a company (R in the opportunity score). */
export const RELATIONSHIP_LABELS: Record<RelationshipLevel, string> = {
  contact: "Contact in our sheet",
  contacted: "We contacted them",
  reply: "They replied",
  meeting: "Meeting held",
  submitted: "Profiles submitted",
  requirement: "Buyer-confirmed requirement",
  interview: "Interview",
  offer: "Offer made",
  placed: "Placement",
};
