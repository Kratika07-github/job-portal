import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  addOpportunityOutcome,
  changeOpportunityStatus,
  fetchOpportunityContacts,
  fetchOpportunityOutcomes,
  fetchRequirements,
  type LostReason,
  type OpportunityStatus,
  type OutcomeIn,
  type SalesChannel,
  type SalesStage,
} from "../api";
import { ErrorBox, Loading } from "./ui";
import { formatDate } from "../lib/format";

// Sales steps on an opportunity (design doc "Sales outcomes on opportunities", Kratika's notes, 1 Dec).
// Steps are append-only: a wrong entry is corrected with a new step and a note.

export const SALES_STAGES: { value: SalesStage; label: string }[] = [
  { value: "contacted", label: "Contacted" },
  { value: "reply", label: "Reply" },
  { value: "meeting", label: "Meeting" },
  { value: "submitted", label: "Submitted" },
  { value: "interview", label: "Interview" },
  { value: "offer", label: "Offer" },
  { value: "placed", label: "Placed" },
  { value: "lost", label: "Lost" },
];
export const SALES_LABELS = Object.fromEntries(SALES_STAGES.map((s) => [s.value, s.label])) as Record<SalesStage, string>;
const CHANNELS: { value: SalesChannel; label: string }[] = [
  { value: "email", label: "Email" },
  { value: "linkedin", label: "LinkedIn" },
  { value: "phone", label: "Phone" },
  { value: "vendor_portal", label: "Vendor portal" },
  { value: "referral", label: "Referral" },
  { value: "other", label: "Other" },
];
const CHANNEL_LABELS = Object.fromEntries(CHANNELS.map((c) => [c.value, c.label])) as Record<string, string>;
const LOST_REASONS: { value: LostReason; label: string }[] = [
  { value: "no_reply", label: "No reply" },
  { value: "no_offshore", label: "No offshore delivery" },
  { value: "rate", label: "Rate" },
  { value: "filled_elsewhere", label: "Filled elsewhere" },
  { value: "on_hold", label: "On hold" },
  { value: "not_a_fit", label: "Not a fit" },
  { value: "no_candidate", label: "We had no candidate" },
  { value: "other", label: "Other" },
];
const LOST_LABELS = Object.fromEntries(LOST_REASONS.map((r) => [r.value, r.label])) as Record<string, string>;
const UNITS = ["hour", "day", "week", "month", "year"] as const;
const SUGGEST_LABEL: Partial<Record<OpportunityStatus, string>> = { buyer_qualification: "Qualifying" };

const today = () => new Date().toISOString().slice(0, 10);
const field = "min-h-10 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white";

/** Openings that can be named on a submitted / interview / offer / placed step (from the evidence list). */
export type StepJob = { id: number; title: string | null };

export default function SalesSteps({ id, jobs }: { id: number; jobs: StepJob[] }) {
  const qc = useQueryClient();
  const steps = useQuery({ queryKey: ["opportunity-outcomes", id], queryFn: () => fetchOpportunityOutcomes(id) });
  const contacts = useQuery({
    queryKey: ["opportunity-contacts", id],
    queryFn: () => fetchOpportunityContacts(id),
    staleTime: 5 * 60_000,
  });
  const reqs = useQuery({
    queryKey: ["requirements", { triggerId: id }],
    queryFn: () => fetchRequirements({ triggerId: id, page: 1, pageSize: 50 }),
  });
  const [requirementId, setRequirementId] = useState("");
  const [stage, setStage] = useState<SalesStage>("contacted");
  const [day, setDay] = useState(today());
  const [channel, setChannel] = useState<SalesChannel | "">("email");
  const [contactId, setContactId] = useState("");
  const [jobIds, setJobIds] = useState<number[]>([]);
  const [candidates, setCandidates] = useState("");
  const [amount, setAmount] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [unit, setUnit] = useState<(typeof UNITS)[number]>("hour");
  const [reason, setReason] = useState<LostReason | "">("");
  const [note, setNote] = useState("");
  const [suggest, setSuggest] = useState<OpportunityStatus | null>(null);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["opportunity-outcomes", id] });
    qc.invalidateQueries({ queryKey: ["opportunity", id] });
    qc.invalidateQueries({ queryKey: ["opportunities"] });
    qc.invalidateQueries({ queryKey: ["demand-stats"] });
    qc.invalidateQueries({ queryKey: ["outcome-summary"] });
    qc.invalidateQueries({ queryKey: ["requirement"] });
  };

  const add = useMutation({
    mutationFn: (body: OutcomeIn) => addOpportunityOutcome(id, body),
    onSuccess: (out) => {
      setNote("");
      setCandidates("");
      setAmount("");
      setReason("");
      setJobIds([]);
      setRequirementId("");
      setSuggest(out.suggest_status);
      refresh();
    },
  });
  // the offer after a first contact: a person decides, nothing changes on its own (Kratika, 1 Dec)
  const accept = useMutation({
    mutationFn: (to: OpportunityStatus) => changeOpportunityStatus(id, to, "after the first contact"),
    onSuccess: () => {
      setSuggest(null);
      refresh();
    },
  });

  const withChannel = stage === "contacted" || stage === "reply";
  const withContact = stage === "contacted" || stage === "reply" || stage === "meeting";
  const withJobs = stage === "submitted" || stage === "interview" || stage === "offer" || stage === "placed";
  // a step on a buyer-confirmed requirement (only the ones still open)
  const openReqs = (reqs.data?.items ?? []).filter((r) => r.counts_as_confirmed && r.status !== "filled");
  const withRequirement = (withJobs || stage === "lost") && openReqs.length > 0;

  const submit = () => {
    const body: OutcomeIn = { stage, happened_on: day };
    if (withChannel && channel) body.channel = channel;
    if (withContact && contactId) body.contact_id = Number(contactId);
    if (withJobs && jobIds.length) body.job_ids = jobIds;
    if (withRequirement && requirementId) body.requirement_id = Number(requirementId);
    if (stage === "submitted" && candidates) body.candidates = Number(candidates);
    if (stage === "placed" && amount) body.rate = { amount: Number(amount), currency: currency.trim().toUpperCase(), unit };
    if (stage === "lost" && reason) body.lost_reason = reason;
    if (note.trim()) body.note = note.trim();
    add.mutate(body);
  };
  const missing = stage === "lost" && !reason ? "Choose why it was lost" : day > today() ? "The date cannot be in the future" : null;
  const contactName = (cid?: number) => {
    const c = contacts.data?.find((p) => p.id === cid);
    return c ? c.name || c.title || "contact" : cid ? `contact ${cid}` : null;
  };

  return (
    <div className="flex flex-col gap-2 p-3 rounded-lg border border-line bg-white">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-muted">Sales steps</span>
        {steps.data?.outcome_stage ? (
          <span className="text-xs font-semibold text-body">Now: {SALES_LABELS[steps.data.outcome_stage]}</span>
        ) : null}
      </div>

      {steps.isLoading ? <Loading /> : null}
      {steps.isError ? <ErrorBox error={steps.error} /> : null}
      {steps.data && steps.data.items.length === 0 ? (
        <p className="m-0 text-xs text-muted">No sales steps yet.</p>
      ) : null}
      {steps.data && steps.data.items.length > 0 ? (
        <ol className="m-0 pl-4 text-xs flex flex-col gap-1">
          {steps.data.items.map((s) => (
            <li key={s.id}>
              <span className="font-semibold">{formatDate(s.happened_on)}: {SALES_LABELS[s.stage]}</span>
              {s.channel ? ` · ${CHANNEL_LABELS[s.channel] ?? s.channel}` : ""}
              {s.contact_id ? ` · ${contactName(s.contact_id)}` : ""}
              {s.candidates != null ? ` · ${s.candidates} profile${s.candidates === 1 ? "" : "s"}` : ""}
              {s.rate ? ` · ${s.rate.currency} ${s.rate.amount}/${s.rate.unit}` : ""}
              {s.lost_reason ? ` · ${LOST_LABELS[s.lost_reason] ?? s.lost_reason}` : ""}
              {s.job_ids?.length ? ` · ${s.job_ids.length} opening${s.job_ids.length === 1 ? "" : "s"}` : ""}
              {s.requirement_id ? ` · ${reqs.data?.items.find((r) => r.id === s.requirement_id)?.title ?? `requirement ${s.requirement_id}`}` : ""}
              {s.note ? <span className="text-muted"> · {s.note}</span> : null}
            </li>
          ))}
        </ol>
      ) : null}

      {suggest ? (
        <div role="status" className="flex flex-wrap items-center gap-2 p-2 rounded-lg bg-brand-soft text-sm">
          <span>First contact logged. Start qualifying this opportunity?</span>
          <button
            type="button"
            disabled={accept.isPending}
            onClick={() => accept.mutate(suggest)}
            className="min-h-9 px-3 rounded-lg text-sm font-semibold bg-brand text-white border border-brand disabled:opacity-50"
          >
            Move to {SUGGEST_LABEL[suggest] ?? suggest}
          </button>
          <button type="button" onClick={() => setSuggest(null)} className="min-h-9 px-3 rounded-lg text-sm font-semibold bg-white border border-[#D0D5DD]">
            Not now
          </button>
          {accept.isError ? (
            <span role="alert" className="text-xs text-[#B42318]">
              {accept.error instanceof Error ? accept.error.message : String(accept.error)}
            </span>
          ) : null}
        </div>
      ) : null}

      <form
        className="flex flex-col gap-2 pt-2 border-t border-line-soft"
        onSubmit={(e) => {
          e.preventDefault();
          if (!missing) submit();
        }}
      >
        <div className="flex flex-wrap gap-2">
          <label className="flex flex-col gap-1 text-xs text-body flex-[1_1_120px]">
            Step
            <select value={stage} onChange={(e) => setStage(e.target.value as SalesStage)} className={field}>
              {SALES_STAGES.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-xs text-body flex-[1_1_120px]">
            Date
            <input type="date" value={day} max={today()} onChange={(e) => setDay(e.target.value)} className={field} />
          </label>
          {withChannel ? (
            <label className="flex flex-col gap-1 text-xs text-body flex-[1_1_120px]">
              Channel
              <select value={channel} onChange={(e) => setChannel(e.target.value as SalesChannel | "")} className={field}>
                <option value="">—</option>
                {CHANNELS.map((c) => (
                  <option key={c.value} value={c.value}>
                    {c.label}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
        </div>

        {withContact ? (
          <label className="flex flex-col gap-1 text-xs text-body">
            Contact person
            <select value={contactId} onChange={(e) => setContactId(e.target.value)} className={field}>
              <option value="">{contacts.isLoading ? "Loading contacts…" : contacts.data?.length ? "—" : "No contacts for this company"}</option>
              {(contacts.data ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {[c.name, c.title, c.role].filter(Boolean).join(" · ") || `Contact ${c.id}`}
                </option>
              ))}
            </select>
          </label>
        ) : null}

        {withRequirement ? (
          <label className="flex flex-col gap-1 text-xs text-body">
            For requirement (optional)
            <select value={requirementId} onChange={(e) => setRequirementId(e.target.value)} className={field}>
              <option value="">—</option>
              {openReqs.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.title}
                  {r.positions != null ? ` (${r.positions})` : ""}
                </option>
              ))}
            </select>
          </label>
        ) : null}

        {withJobs && jobs.length > 0 ? (
          <fieldset className="m-0 p-0 border-0 flex flex-col gap-1 text-xs text-body">
            <legend className="mb-1">Openings (optional)</legend>
            <div className="max-h-[120px] overflow-auto flex flex-col gap-1">
              {jobs.map((j) => (
                <label key={j.id} className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={jobIds.includes(j.id)}
                    onChange={(e) => setJobIds(e.target.checked ? [...jobIds, j.id] : jobIds.filter((x) => x !== j.id))}
                  />
                  {j.title ?? `Job ${j.id}`}
                </label>
              ))}
            </div>
          </fieldset>
        ) : null}

        {stage === "submitted" ? (
          <label className="flex flex-col gap-1 text-xs text-body">
            Profiles sent (a number, no names)
            <input type="number" min={0} max={1000} value={candidates} onChange={(e) => setCandidates(e.target.value)} className={field} />
          </label>
        ) : null}

        {stage === "placed" ? (
          <div className="flex flex-wrap gap-2">
            <label className="flex flex-col gap-1 text-xs text-body flex-[1_1_100px]">
              Agreed rate
              <input type="number" min={0} step="any" value={amount} onChange={(e) => setAmount(e.target.value)} className={field} />
            </label>
            <label className="flex flex-col gap-1 text-xs text-body flex-[0_1_80px]">
              Currency
              <input type="text" maxLength={3} value={currency} onChange={(e) => setCurrency(e.target.value)} className={field} />
            </label>
            <label className="flex flex-col gap-1 text-xs text-body flex-[0_1_100px]">
              Per
              <select value={unit} onChange={(e) => setUnit(e.target.value as (typeof UNITS)[number])} className={field}>
                {UNITS.map((u) => (
                  <option key={u} value={u}>
                    {u}
                  </option>
                ))}
              </select>
            </label>
          </div>
        ) : null}

        {stage === "lost" ? (
          <label className="flex flex-col gap-1 text-xs text-body">
            Why it was lost
            <select value={reason} onChange={(e) => setReason(e.target.value as LostReason | "")} className={field}>
              <option value="">Choose a reason</option>
              {LOST_REASONS.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
          </label>
        ) : null}

        <label className="flex flex-col gap-1 text-xs text-body">
          Note (optional)
          <input
            type="text"
            maxLength={2000}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="e.g. spoke to the delivery lead"
            className={field}
          />
          <span className="font-semibold text-[#9A3412]">No personal data about candidates (no names, CVs or contact details).</span>
        </label>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="submit"
            disabled={add.isPending || !!missing}
            className="min-h-10 px-3.5 rounded-lg text-sm font-semibold bg-brand text-white border border-brand disabled:opacity-50"
          >
            Add step
          </button>
          {missing ? <span className="text-xs text-muted">{missing}</span> : null}
          <span className="text-xs text-muted">Steps cannot be edited: add a new step with a note to correct one.</span>
        </div>
        {add.isError ? (
          <p role="alert" className="m-0 text-xs text-[#B42318]">
            {add.error instanceof Error ? add.error.message : String(add.error)}
          </p>
        ) : null}
      </form>
    </div>
  );
}
