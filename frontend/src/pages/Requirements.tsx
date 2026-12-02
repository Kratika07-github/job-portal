import { Fragment, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  changeOpportunityStatus,
  changeRequirementStatus,
  fetchRequirement,
  fetchRequirementSummary,
  fetchRequirements,
  fetchSkillOptions,
  type BuyerAnswer,
  type OpportunityStatus,
  type Requirement,
  type RequirementStatus,
  type User,
} from "../api";
import RequirementForm from "../components/RequirementForm";
import { SALES_LABELS } from "../components/SalesSteps";
import { Card, ErrorBox, Loading, PageHeader } from "../components/ui";
import { formatDate, formatDateTime } from "../lib/format";
import {
  ENGAGEMENT_LABELS,
  FAMILY_LABELS,
  familyLabel,
  REQUIREMENT_ACTIONS,
  REQUIREMENT_CHANNEL_LABELS,
  REQUIREMENT_STATUS_LABELS,
  REQUIREMENT_STATUS_TONES,
} from "../lib/labels";

// Confirmed Requirements (System 1 plan, object 3): what an authorized buyer told us they need. Sales adds them,
// an admin confirms them; only confirmed ones count as buyer-confirmed openings.

const PAGE_SIZE = 25;
const STATUS_FILTERS: { value: string; label: string }[] = [
  { value: "open", label: "Open (waiting + confirmed)" },
  { value: "pending_review", label: "Waiting for admin review" },
  { value: "active", label: "Confirmed, still open" },
  { value: "filled", label: "Filled" },
  { value: "cancelled", label: "Cancelled" },
  { value: "rejected", label: "Rejected" },
  { value: "all", label: "All" },
];

export function RequirementStatusBadge({ status }: { status: RequirementStatus }) {
  return (
    <span className={`inline-block px-2.5 py-0.5 rounded-full text-xs font-semibold whitespace-nowrap ${REQUIREMENT_STATUS_TONES[status]}`}>
      {REQUIREMENT_STATUS_LABELS[status] ?? status}
    </span>
  );
}

const ANSWER_SHORT: Record<BuyerAnswer, string> = { yes: "yes", no: "no", unknown: "?" };
const positionsText = (n: number | null) => (n == null ? "not given" : String(n));

export default function Requirements({ user }: { user: User }) {
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "open";
  const roleFamily = params.get("family") ?? "";
  const company = params.get("company") ?? "";
  const page = Math.max(1, Number(params.get("page") ?? "1") || 1);
  const openParam = Number(params.get("open") ?? "") || null;
  const [companyInput, setCompanyInput] = useState(company);
  const [open, setOpen] = useState<number | null>(openParam);
  const [adding, setAdding] = useState(false);
  const [added, setAdded] = useState<Requirement | null>(null);

  useEffect(() => setOpen(openParam), [openParam]);

  const update = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    if (!("page" in changes)) next.delete("page");
    setParams(next, { replace: true });
  };

  useEffect(() => {
    const t = setTimeout(() => {
      if (companyInput.trim() !== company) update({ company: companyInput.trim() });
    }, 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [companyInput]);

  const summary = useQuery({ queryKey: ["requirement-summary"], queryFn: fetchRequirementSummary });
  const list = useQuery({
    queryKey: ["requirements", { status, roleFamily, company, page }],
    queryFn: () => fetchRequirements({ status: status === "all" ? "" : status, roleFamily, company, page, pageSize: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  const s = summary.data;

  return (
    <>
      <PageHeader
        title="Requirements"
        subtitle="What buyers told us they need. Sales adds them; an admin confirms them."
        action={
          <button
            type="button"
            onClick={() => {
              setAdding(!adding);
              setAdded(null);
            }}
            className="min-h-10 px-3.5 rounded-lg text-sm font-semibold bg-brand text-white border border-brand"
          >
            {adding ? "Close form" : "Add requirement"}
          </button>
        }
      />

      {summary.isError ? <ErrorBox error={summary.error} /> : null}
      {s ? (
        <Card>
          <div className="grid grid-cols-[repeat(auto-fit,minmax(150px,1fr))] gap-4">
            <MiniStat
              label="Buyer-confirmed openings"
              value={s.buyer_confirmed.positions_known}
              hint={
                s.buyer_confirmed.positions_unknown
                  ? `+ ${s.buyer_confirmed.positions_unknown} requirement${s.buyer_confirmed.positions_unknown === 1 ? "" : "s"} with no number given`
                  : "positions the buyers gave"
              }
            />
            <MiniStat label="Confirmed requirements" value={s.buyer_confirmed.requirements} hint="still open" />
            <MiniStat label="Waiting for review" value={s.pending_review} hint={user.is_admin ? "you can confirm these" : "an admin confirms"} />
            <MiniStat label="Confirmed this month" value={s.confirmed_this_month} />
            <MiniStat label="Filled" value={s.filled.requirements} hint={`${s.filled.positions} positions`} />
          </div>
        </Card>
      ) : null}

      {adding ? (
        <Card>
          <h2 className="m-0 mb-3 font-display text-lg font-semibold">New requirement</h2>
          <p className="m-0 mb-4 text-sm text-muted">
            Only what the buyer said. Leave anything they did not say empty. To add one from a hiring signal, open it on the{" "}
            <Link to="/opportunities" className="text-brand font-semibold">Opportunities</Link> page instead.
          </p>
          <RequirementForm
            onDone={(r) => {
              setAdding(false);
              setAdded(r);
              if (user.is_admin) setOpen(r.id); // an admin reviews it right away
            }}
            onCancel={() => setAdding(false)}
          />
        </Card>
      ) : null}
      {added ? (
        <p role="status" className="m-0 p-4 rounded-lg bg-[#E7F6EC] border border-[#ABEFC6] text-[#11692F] text-sm">
          Saved: {added.title} at {added.company}.{" "}
          {user.is_admin ? "It is open below: check the facts and confirm it." : "It is waiting for an admin to review it."}
        </p>
      ) : null}

      <section aria-label="Filters" className="bg-white border border-line rounded-xl p-4 flex flex-wrap items-end gap-4">
        <div className="flex-[2_1_200px] flex flex-col gap-1.5">
          <label htmlFor="rq" className="text-[13px] font-medium text-body">Search company</label>
          <input
            id="rq"
            type="search"
            value={companyInput}
            onChange={(e) => setCompanyInput(e.target.value)}
            className="min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white"
          />
        </div>
        <div className="flex-[1_1_180px] flex flex-col gap-1.5">
          <label htmlFor="rstatus" className="text-[13px] font-medium text-body">Status</label>
          <select
            id="rstatus"
            value={status}
            onChange={(e) => update({ status: e.target.value === "open" ? "" : e.target.value })}
            className="min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white"
          >
            {STATUS_FILTERS.map((f) => (
              <option key={f.value} value={f.value}>
                {f.label}
              </option>
            ))}
          </select>
        </div>
        <div className="flex-[1_1_160px] flex flex-col gap-1.5">
          <label htmlFor="rfamily" className="text-[13px] font-medium text-body">Skill area</label>
          <select
            id="rfamily"
            value={roleFamily}
            onChange={(e) => update({ family: e.target.value })}
            className="min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white"
          >
            <option value="">All</option>
            {Object.entries(FAMILY_LABELS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </div>
      </section>

      {list.isError ? <ErrorBox error={list.error} /> : null}
      {list.isLoading ? <Loading /> : null}
      {list.data && list.data.items.length === 0 ? (
        <Card>
          <p className="m-0 text-sm text-muted">
            No requirements here yet. When a buyer tells you what they need, add it with “Add requirement” or from an
            opportunity.
          </p>
        </Card>
      ) : null}
      {list.data && list.data.items.length > 0 ? (
        <Card className="p-0 overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="text-left text-muted text-xs uppercase tracking-wide bg-canvas">
                  <th scope="col" className="px-5 py-3 font-semibold">Company / role</th>
                  <th scope="col" className="px-3 py-3 font-semibold">Skill area</th>
                  <th scope="col" className="px-3 py-3 font-semibold">Positions</th>
                  <th scope="col" className="px-3 py-3 font-semibold" title="Buyer's answers: delivery from India / through a vendor">
                    India · vendor
                  </th>
                  <th scope="col" className="px-3 py-3 font-semibold">Status</th>
                  <th scope="col" className="px-3 py-3 font-semibold">Buyer said on</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((r) => (
                  <Fragment key={r.id}>
                    <tr className="border-t border-line-soft align-top">
                      <td className="px-5 py-3">
                        <button
                          type="button"
                          aria-expanded={open === r.id}
                          onClick={() => setOpen(open === r.id ? null : r.id)}
                          className="bg-transparent border-0 p-0 text-left cursor-pointer flex flex-col gap-0.5"
                        >
                          <span className="font-semibold text-ink">{r.company}</span>
                          <span className="text-brand">{r.title}</span>
                        </button>
                      </td>
                      <td className="px-3 py-3 whitespace-nowrap">{r.role_family ? familyLabel(r.role_family) : "—"}</td>
                      <td className="px-3 py-3 whitespace-nowrap">{positionsText(r.positions)}</td>
                      <td className="px-3 py-3 whitespace-nowrap">
                        {ANSWER_SHORT[r.india_delivery]} · {ANSWER_SHORT[r.vendor_accepted]}
                      </td>
                      <td className="px-3 py-3"><RequirementStatusBadge status={r.status} /></td>
                      <td className="px-3 py-3 whitespace-nowrap">{formatDate(r.buyer_said_on)}</td>
                    </tr>
                    {open === r.id ? (
                      <tr className="bg-canvas">
                        <td colSpan={6} className="px-5 py-4">
                          <RequirementPanel id={r.id} user={user} />
                        </td>
                      </tr>
                    ) : null}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
          {list.data.pages > 1 ? (
            <nav aria-label="Pages" className="flex items-center justify-between px-5 py-3 border-t border-line-soft text-sm">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => update({ page: String(page - 1) })}
                className="min-h-10 px-3.5 rounded-lg border border-[#D0D5DD] bg-white font-semibold disabled:opacity-40"
              >
                Previous
              </button>
              <span className="text-muted">
                Page {page} of {list.data.pages}
              </span>
              <button
                type="button"
                disabled={page >= list.data.pages}
                onClick={() => update({ page: String(page + 1) })}
                className="min-h-10 px-3.5 rounded-lg border border-[#D0D5DD] bg-white font-semibold disabled:opacity-40"
              >
                Next
              </button>
            </nav>
          ) : null}
        </Card>
      ) : null}
    </>
  );
}

function MiniStat({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs text-muted font-medium">{label}</span>
      <span className="font-display text-2xl font-semibold">{value}</span>
      {hint ? <span className="text-xs text-muted">{hint}</span> : null}
    </div>
  );
}

/** One requirement: the buyer's facts, status steps, history and its sales steps. */
export function RequirementPanel({ id, user }: { id: number; user: User }) {
  const qc = useQueryClient();
  const detail = useQuery({ queryKey: ["requirement", id], queryFn: () => fetchRequirement(id) });
  const skills = useQuery({ queryKey: ["skill-options"], queryFn: fetchSkillOptions, staleTime: Infinity });
  const [editing, setEditing] = useState(false);
  // reject / cancel ask "sure?" and a reason first; the other steps take no note (2 Dec: a note typed for a cancel
  // was saved on a confirm)
  const [ending, setEnding] = useState<"rejected" | "cancelled" | null>(null);
  const [reason, setReason] = useState("");
  const [suggest, setSuggest] = useState<OpportunityStatus | null>(null);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["requirement", id] });
    qc.invalidateQueries({ queryKey: ["requirements"] });
    qc.invalidateQueries({ queryKey: ["requirement-summary"] });
  };
  const step = useMutation({
    mutationFn: ({ to, note }: { to: RequirementStatus; note: string }) => changeRequirementStatus(id, to, note),
    onSuccess: (out) => {
      setEnding(null);
      setReason("");
      setSuggest(out.suggest_trigger_status);
      refresh();
    },
  });
  // after a confirm: the opportunity can be confirmed too, but only when the admin says so
  const accept = useMutation({
    mutationFn: () => changeOpportunityStatus(detail.data!.trigger_id as number, "confirmed", `requirement ${id} confirmed`),
    onSuccess: () => {
      setSuggest(null);
      qc.invalidateQueries({ queryKey: ["opportunities"] });
      qc.invalidateQueries({ queryKey: ["opportunity", detail.data?.trigger_id] });
    },
  });

  if (detail.isLoading) return <Loading />;
  if (detail.isError) return <ErrorBox error={detail.error} />;
  const d = detail.data;
  if (!d) return null;

  const skillName = (sid: string) => skills.data?.find((o) => o.id === sid)?.label ?? sid;
  const canEdit = !["filled", "cancelled", "rejected"].includes(d.status) && (d.status === "pending_review" || !!user.is_admin);
  const needsReason = (to: RequirementStatus) => to === "rejected" || to === "cancelled";

  if (editing) {
    return (
      <div className="flex flex-col gap-3">
        <span className="text-xs font-semibold uppercase tracking-wide text-muted">Correct the facts</span>
        <RequirementForm
          initial={d}
          onDone={() => {
            setEditing(false);
            refresh();
          }}
          onCancel={() => setEditing(false)}
        />
      </div>
    );
  }

  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <div className="flex flex-col gap-4 min-w-0">
        <dl className="m-0 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 text-sm">
          <dt className="text-muted">Positions</dt>
          <dd className="m-0">{positionsText(d.positions)}</dd>
          <dt className="text-muted">Must-have skills</dt>
          <dd className="m-0">{d.skills_mandatory.length ? d.skills_mandatory.map(skillName).join(", ") : "—"}</dd>
          <dt className="text-muted">Nice-to-have</dt>
          <dd className="m-0">{d.skills_preferred.length ? d.skills_preferred.map(skillName).join(", ") : "—"}</dd>
          {d.other_skills.length ? (
            <>
              <dt className="text-muted">Other skills</dt>
              <dd className="m-0">{d.other_skills.join(", ")}</dd>
            </>
          ) : null}
          <dt className="text-muted">Delivery from India</dt>
          <dd className="m-0">{answer(d.india_delivery)}</dd>
          <dt className="text-muted">Through a vendor</dt>
          <dd className="m-0">{answer(d.vendor_accepted)}</dd>
          <dt className="text-muted">Engagement</dt>
          <dd className="m-0">{d.engagement_model ? ENGAGEMENT_LABELS[d.engagement_model] : "not said"}</dd>
          <dt className="text-muted">Rate</dt>
          <dd className="m-0">{d.rate ? `${d.rate.currency} ${d.rate.amount} per ${d.rate.unit}` : "not given"}</dd>
          <dt className="text-muted">Start · duration</dt>
          <dd className="m-0">
            {d.start_date ? formatDate(d.start_date) : "not given"} ·{" "}
            {d.duration_months ? `${d.duration_months} month${d.duration_months === 1 ? "" : "s"}` : "not given"}
          </dd>
          {d.delivery_note ? (
            <>
              <dt className="text-muted">Conditions</dt>
              <dd className="m-0">{d.delivery_note}</dd>
            </>
          ) : null}
          <dt className="text-muted">Confirmed by buyer</dt>
          <dd className="m-0">
            {[d.buyer_contact?.name ?? d.buyer_name, d.buyer_contact?.title ?? d.buyer_role].filter(Boolean).join(", ") || "—"}
            {d.confirmed_via ? ` · ${REQUIREMENT_CHANNEL_LABELS[d.confirmed_via]}` : ""} · {formatDate(d.buyer_said_on)}
          </dd>
          {d.trigger_id != null ? (
            <>
              <dt className="text-muted">From signal</dt>
              <dd className="m-0">
                <Link to={`/opportunities?company=${encodeURIComponent(d.company)}`} className="text-brand font-semibold">
                  Opportunity #{d.trigger_id}
                </Link>
                {d.signal?.score != null ? <span className="text-muted"> · score then {d.signal.score}</span> : null}
              </dd>
            </>
          ) : null}
          {d.job_ids.length ? (
            <>
              <dt className="text-muted">Openings</dt>
              <dd className="m-0 flex flex-wrap gap-2">
                {d.job_ids.map((j) => (
                  <Link key={j} to={`/jobs/${j}`} className="text-brand">
                    job {j}
                  </Link>
                ))}
              </dd>
            </>
          ) : null}
          {d.note ? (
            <>
              <dt className="text-muted">Note</dt>
              <dd className="m-0">{d.note}</dd>
            </>
          ) : null}
        </dl>

        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-semibold uppercase tracking-wide text-muted">Sales steps on this requirement</span>
          {d.outcomes.length === 0 ? (
            <p className="m-0 text-xs text-muted">None yet. Log submissions and interviews in the opportunity's sales steps and pick this requirement.</p>
          ) : (
            <ol className="m-0 pl-4 text-xs flex flex-col gap-1">
              {d.outcomes.map((o) => (
                <li key={o.id}>
                  <span className="font-semibold">{formatDate(o.happened_on)}: {SALES_LABELS[o.stage]}</span>
                  {o.candidates != null ? ` · ${o.candidates} profile${o.candidates === 1 ? "" : "s"}` : ""}
                  {o.note ? <span className="text-muted"> · {o.note}</span> : null}
                </li>
              ))}
            </ol>
          )}
        </div>
      </div>

      <div className="flex flex-col gap-4 min-w-0">
        <div className="flex flex-col gap-2 p-3 rounded-lg border border-line bg-white">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold uppercase tracking-wide text-muted">Status</span>
            <RequirementStatusBadge status={d.status} />
          </div>
          {d.confirm_blocker ? <p className="m-0 text-xs text-[#7A4B00]">Cannot be confirmed yet: {d.confirm_blocker}.</p> : null}
          {d.allowed_steps.length > 0 && ending ? (
            <div role="group" aria-label={ending === "rejected" ? "Reject" : "Cancel"} className="flex flex-col gap-2 p-2 rounded-lg bg-[#FEF3F2]">
              <label htmlFor={`rreason-${id}`} className="text-sm font-semibold text-[#B42318]">
                {ending === "rejected" ? "Reject this requirement? Why?" : "Cancel this requirement? Why?"}
              </label>
              <input
                id={`rreason-${id}`}
                type="text"
                autoFocus
                value={reason}
                maxLength={2000}
                onChange={(e) => setReason(e.target.value)}
                placeholder={ending === "rejected" ? "e.g. buyer uses W2 only" : "e.g. client put the project on hold"}
                className="min-h-10 box-border px-3 border border-[#FECDCA] rounded-lg text-sm bg-white"
              />
              <p className="m-0 text-xs text-[#B42318]">This cannot be undone.</p>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={step.isPending || !reason.trim()}
                  onClick={() => step.mutate({ to: ending, note: reason.trim() })}
                  className="min-h-10 px-3.5 rounded-lg text-sm font-semibold border bg-[#B42318] text-white border-[#B42318] disabled:opacity-50"
                >
                  {ending === "rejected" ? "Yes, reject it" : "Yes, cancel it"}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setEnding(null);
                    setReason("");
                  }}
                  className="min-h-10 px-3.5 rounded-lg text-sm font-semibold bg-white border border-[#D0D5DD]"
                >
                  Go back
                </button>
              </div>
            </div>
          ) : d.allowed_steps.length > 0 ? (
            <div className="flex flex-wrap gap-2">
              {[...d.allowed_steps.filter((to) => !needsReason(to)), ...d.allowed_steps.filter(needsReason)].map((to) => (
                <button
                  key={to}
                  type="button"
                  disabled={step.isPending || (to === "confirmed" && !!d.confirm_blocker)}
                  onClick={() => (needsReason(to) ? setEnding(to as "rejected" | "cancelled") : step.mutate({ to, note: "" }))}
                  className={`min-h-10 px-3.5 rounded-lg text-sm font-semibold border disabled:opacity-50 ${
                    needsReason(to) ? "bg-white text-[#B42318] border-[#FECDCA] hover:bg-[#FEF3F2]" : "bg-brand text-white border-brand"
                  }`}
                >
                  {REQUIREMENT_ACTIONS[to]}
                </button>
              ))}
            </div>
          ) : d.status === "pending_review" ? (
            <p className="m-0 text-xs text-muted">An admin reviews and confirms it.</p>
          ) : (
            <p className="m-0 text-xs text-muted">No further steps.</p>
          )}
          {step.isError ? (
            <p role="alert" className="m-0 text-xs text-[#B42318]">
              {step.error instanceof Error ? step.error.message : String(step.error)}
            </p>
          ) : null}
          {canEdit ? (
            <button type="button" onClick={() => setEditing(true)} className="self-start bg-transparent border-0 p-0 text-sm font-semibold text-brand cursor-pointer">
              Correct the facts
            </button>
          ) : null}
        </div>

        {suggest && d.trigger_id != null ? (
          <div role="status" className="flex flex-wrap items-center gap-2 p-2 rounded-lg bg-brand-soft text-sm">
            <span>Requirement confirmed. Confirm opportunity #{d.trigger_id} too?</span>
            <button
              type="button"
              disabled={accept.isPending}
              onClick={() => accept.mutate()}
              className="min-h-9 px-3 rounded-lg text-sm font-semibold bg-brand text-white border border-brand disabled:opacity-50"
            >
              Confirm opportunity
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

        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-semibold uppercase tracking-wide text-muted">History</span>
          <ol className="m-0 pl-4 text-xs flex flex-col gap-1">
            {d.history.map((h, i) => (
              <li key={i}>
                {formatDateTime(h.at)}:{" "}
                {h.action === "created"
                  ? "added"
                  : h.action === "edited"
                    ? `corrected ${(h.fields ?? []).map((f) => f.replace(/_/g, " ")).join(", ")}`
                    : `${h.from ? `${REQUIREMENT_STATUS_LABELS[h.from as RequirementStatus] ?? h.from} → ` : ""}${
                        REQUIREMENT_STATUS_LABELS[h.to as RequirementStatus] ?? h.to
                      }`}
                {h.note ? <span className="text-muted"> · {h.note}</span> : null}
              </li>
            ))}
          </ol>
        </div>
      </div>
    </div>
  );
}

function answer(a: BuyerAnswer) {
  if (a === "yes") return <span className="font-semibold text-[#11692F]">Yes, the buyer said so</span>;
  if (a === "no") return <span className="font-semibold text-[#B42318]">No</span>;
  return <span className="text-muted">Not asked / not said</span>;
}
