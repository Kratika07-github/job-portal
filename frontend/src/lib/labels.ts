import type { BuyerAnswer, EngagementModel, RelationshipLevel, RequirementChannel, RequirementStatus } from "../api";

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
  pending_review: "bg-[#FFF4E5] text-[#7A4B00]",
  confirmed: "bg-[#E7F6EC] text-[#11692F]",
  sourcing: "bg-brand-soft text-brand-dark",
  submitted: "bg-[#F4EBFF] text-[#5B21B6]",
  on_hold: "bg-[#F2F4F7] text-body",
  filled: "bg-[#E7F6EC] text-[#11692F]",
  cancelled: "bg-[#F2F4F7] text-muted",
  rejected: "bg-[#FEF3F2] text-[#B42318]",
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
