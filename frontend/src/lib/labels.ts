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
  Eligible: "#1d8a55",
  Likely: "#2fa38f",
  Review: "#d9a23a",
  Unconfirmed: "#b5c3bb",
  "Location limited": "#e07b3a",
  Restricted: "#d64545",
};
export const eligibilityTone = (label: string | null | undefined): Tone => (label ? TONE[label] ?? "neutral" : "neutral");

/** Opportunity statuses (Agent 4) in pipeline order with plain-language names and tones. */
export const OPP_STATUS: Record<string, { label: string; tone: Tone }> = {
  detected: { label: "Detected", tone: "neutral" },
  corroborated: { label: "Corroborated", tone: "info" },
  prioritized: { label: "Prioritized", tone: "brand" },
  buyer_qualification: { label: "Buyer qualification", tone: "warning" },
  nurture: { label: "Nurture", tone: "teal" },
  confirmed: { label: "Confirmed", tone: "success" },
  rejected: { label: "Rejected", tone: "danger" },
};
