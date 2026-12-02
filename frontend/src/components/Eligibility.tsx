import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { setCompanyEligibility, type AnswerScope, type CompanyMemory, type JobEligibility, type MemoryScope } from "../api";
import { ELIGIBILITY, formatDate } from "../lib/format";
import { familyLabel } from "../lib/labels";

/**
 * Agent 3 (Offshore Feasibility): can Ziventra supply this job from India? The label, why, the lines of the post
 * behind each check, and what to ask the company. Rules only: "Restricted" needs a written restriction.
 */

export function EligibilityBadge({ label, title }: { label: string | null | undefined; title?: boolean }) {
  if (!label) return null;
  const style = ELIGIBILITY[label];
  return (
    <span
      title={title === false ? undefined : style?.hint}
      className={`px-2 py-0.5 rounded-md text-xs font-semibold ${style?.cls ?? "bg-[#F2F4F7] text-body"}`}
    >
      🇮🇳 {label}
    </span>
  );
}

const CHECK_NAMES: Record<string, string> = { geography: "Location", engagement: "Engagement", legal: "Legal" };
const STATUS: Record<string, { text: string; cls: string }> = {
  confirmed_yes: { text: "Yes", cls: "text-[#11692F]" },
  confirmed_no: { text: "No", cls: "text-[#B42318]" },
  conflicting_evidence: { text: "Mixed signals", cls: "text-[#93370D]" },
  review: { text: "Needs review", cls: "text-[#93370D]" },
  unknown: { text: "Not stated", cls: "text-muted" },
};

function Lines({ lines }: { lines: string[] }) {
  const [open, setOpen] = useState(false);
  if (!lines.length) return null;
  return (
    <span className="inline-flex flex-col">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="self-start text-[11px] font-semibold text-brand bg-transparent border-0 p-0 cursor-pointer"
      >
        {open ? "hide" : "why?"}
      </button>
      {open ? (
        <ul className="m-0 mt-0.5 pl-4 flex flex-col gap-0.5">
          {lines.map((l) => (
            <li key={l} className="text-xs text-muted italic">{l.length > 240 ? `${l.slice(0, 240)}…` : l}</li>
          ))}
        </ul>
      ) : null}
    </span>
  );
}

const SCOPE_TEXT = (a: { scope: MemoryScope | null; role_family: string | null; requirement_id: number | null }) =>
  a.scope === "skill_area"
    ? `only ${familyLabel(a.role_family ?? "")} roles`
    : a.scope === "jobs"
      ? a.requirement_id
        ? `requirement ${a.requirement_id} only`
        : "this job only"
      : "every job of this company";

function CompanyAnswer({
  jobId,
  memory,
  roleFamily,
}: {
  jobId: number;
  memory: CompanyMemory | null | undefined;
  roleFamily?: string | null;
}) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [scope, setScope] = useState<AnswerScope>("company");
  const m = useMutation({
    mutationFn: ({ answer, scope: sc }: { answer: "yes" | "no" | null; scope: AnswerScope }) =>
      setCompanyEligibility(jobId, answer, note, sc),
    onSuccess: () => {
      setOpen(false);
      setNote("");
      qc.invalidateQueries({ queryKey: ["job"] });
      qc.invalidateQueries({ queryKey: ["jobs"] });
    },
  });
  const btn = "min-h-9 px-3 rounded-lg border text-sm font-semibold cursor-pointer disabled:opacity-60";
  const shown = memory?.answer ? memory : null;
  // the shown answer can be forgotten here unless a requirement gave it (cancel the requirement instead)
  const forgetScope: AnswerScope | null =
    shown && shown.source !== "requirement" ? (shown.scope === "jobs" ? "job" : (shown.scope ?? "company")) : null;
  const others = (memory?.answers ?? []).filter(
    (a) => !(shown && a.scope === shown.scope && a.role_family === shown.role_family && a.at === shown.at),
  );
  return (
    <div className="rounded-lg border border-line px-4 py-3 flex flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="m-0 text-xs font-semibold text-muted">What the company told us</h4>
        {!open ? (
          <button type="button" onClick={() => setOpen(true)} className="text-xs font-semibold text-brand bg-transparent border-0 p-0 cursor-pointer">
            {shown ? "change" : "record an answer"}
          </button>
        ) : null}
      </div>
      {shown ? (
        <div className="flex flex-col gap-1">
          <p className="m-0 text-sm text-body">
            {shown.answer === "yes" ? "India delivery is OK" : "No delivery from India"}
            {shown.at ? ` · ${formatDate(shown.at)}` : ""}
            {shown.note ? ` · ${shown.note}` : ""}
            <span className="text-xs text-muted"> ({SCOPE_TEXT(shown)})</span>
          </p>
          {shown.expired ? (
            <p className="m-0 text-xs font-semibold text-[#9A3412]">
              Expired on {formatDate(shown.expires_on)}: no longer used for the label. Ask the company again.
            </p>
          ) : shown.expires_on ? (
            <p className="m-0 text-xs text-muted">Valid until {formatDate(shown.expires_on)}, then ask again.</p>
          ) : null}
        </div>
      ) : !open ? (
        <p className="m-0 text-xs text-muted">
          {others.length ? "No answer covers this job." : "Nothing yet. After talking to the company, record their answer here."}
        </p>
      ) : null}
      {others.length ? (
        <details className="text-xs text-muted">
          <summary className="cursor-pointer">Other answers from this company ({others.length})</summary>
          <ul className="m-0 mt-1 pl-4 flex flex-col gap-0.5">
            {others.map((a) => (
              <li key={`${a.id}-${a.scope}`}>
                {a.answer === "yes" ? "India OK" : "No India"} · {SCOPE_TEXT(a)} · {formatDate(a.at)}
                {a.expired ? " · expired" : a.expires_on ? ` · until ${formatDate(a.expires_on)}` : ""}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
      {open ? (
        <div className="flex flex-col gap-2">
          <fieldset className="m-0 p-0 border-0 flex flex-wrap gap-x-4 gap-y-1 text-sm text-body">
            <legend className="mb-1 text-xs text-muted">The answer is for</legend>
            <label className="flex items-center gap-1.5">
              <input type="radio" name={`scope-${jobId}`} checked={scope === "company"} onChange={() => setScope("company")} />
              Every job of this company
            </label>
            {roleFamily ? (
              <label className="flex items-center gap-1.5">
                <input type="radio" name={`scope-${jobId}`} checked={scope === "skill_area"} onChange={() => setScope("skill_area")} />
                Only {familyLabel(roleFamily)} roles
              </label>
            ) : null}
            <label className="flex items-center gap-1.5">
              <input type="radio" name={`scope-${jobId}`} checked={scope === "job"} onChange={() => setScope("job")} />
              Only this job
            </label>
          </fieldset>
          <input
            value={note}
            onChange={(ev) => setNote(ev.target.value)}
            maxLength={500}
            placeholder="Note (who said it, how): no personal data"
            className="min-h-9 px-3 border border-[#D0D5DD] rounded-lg text-sm"
          />
          <div className="flex flex-wrap gap-2">
            <button type="button" disabled={m.isPending} onClick={() => m.mutate({ answer: "yes", scope })} className={`${btn} border-[#11692F] text-[#11692F] bg-white`}>
              India delivery OK
            </button>
            <button type="button" disabled={m.isPending} onClick={() => m.mutate({ answer: "no", scope })} className={`${btn} border-[#B42318] text-[#B42318] bg-white`}>
              No India delivery
            </button>
            {forgetScope ? (
              <button
                type="button"
                disabled={m.isPending}
                onClick={() => m.mutate({ answer: null, scope: forgetScope })}
                className={`${btn} border-[#D0D5DD] text-body bg-white`}
              >
                Forget the answer shown
              </button>
            ) : null}
            <button type="button" onClick={() => setOpen(false)} className="text-sm text-muted bg-transparent border-0 cursor-pointer">
              Cancel
            </button>
          </div>
          <p className="m-0 text-xs text-muted">A “yes” is used for 6 months, a “no” for a year; then the company is asked again.</p>
          {m.error ? <p className="m-0 text-xs text-[#B42318]">Not saved: {String((m.error as Error).message)}</p> : null}
        </div>
      ) : null}
      {m.data ? <p className="m-0 text-xs text-muted">Saved. {m.data.jobs} jobs of this company re-checked, {m.data.changed} changed label.</p> : null}
    </div>
  );
}

export default function EligibilityBlock({
  e,
  jobId,
  roleFamily,
}: {
  e: JobEligibility | null | undefined;
  jobId?: number;
  roleFamily?: string | null; // Agent 2's skill area: offered as an answer scope
}) {
  if (!e) return null;
  const style = ELIGIBILITY[e.label];
  return (
    <section aria-labelledby="eligibility-title" className="bg-white border border-line rounded-xl p-6 flex flex-col gap-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 id="eligibility-title" className="m-0 text-base font-semibold">India eligibility</h3>
        <span className="text-xs text-muted">
          Checked by our rules{e.version ? ` (v${e.version})` : ""}{e.assessed_at ? ` on ${formatDate(e.assessed_at)}` : ""}
        </span>
      </div>

      <div className="flex flex-col gap-1.5">
        <span className="flex flex-wrap items-center gap-2">
          <EligibilityBadge label={e.label} title={false} />
          {e.india_based ? <span className="text-xs text-muted">Job located in India</span> : null}
        </span>
        {style ? <p className="m-0 text-sm text-body">{style.hint}</p> : null}
      </div>

      {e.reasons.length ? (
        <div className="flex flex-col gap-1">
          <h4 className="m-0 text-xs font-medium text-muted">Why</h4>
          <ul className="m-0 pl-4 flex flex-col gap-0.5">
            {e.reasons.map((r) => (
              <li key={r} className="text-sm text-body break-words">{r.length > 240 ? `${r.slice(0, 240)}…` : r}</li>
            ))}
          </ul>
        </div>
      ) : null}

      <dl className="m-0 flex flex-wrap gap-x-8 gap-y-3">
        {e.checks.map((c) => {
          const st = STATUS[c.status ?? "unknown"] ?? STATUS.unknown;
          return (
            <div key={c.name} className="flex flex-col gap-0.5 min-w-[140px]">
              <dt className="text-xs font-medium text-muted">{CHECK_NAMES[c.name] ?? c.name}</dt>
              <dd className={`m-0 text-sm font-semibold flex items-baseline gap-2 flex-wrap ${st.cls}`}>
                {st.text}
                <Lines lines={[...c.lines, ...c.notes]} />
              </dd>
            </div>
          );
        })}
      </dl>

      {e.notes.length ? (
        <div className="flex flex-col gap-1">
          <h4 className="m-0 text-xs font-medium text-muted">Notes (travel, time zone, rate)</h4>
          <ul className="m-0 pl-4 flex flex-col gap-0.5">
            {e.notes.map((n) => <li key={n} className="text-sm text-body">{n}</li>)}
          </ul>
        </div>
      ) : null}

      {jobId ? <CompanyAnswer jobId={jobId} memory={e.company_memory} roleFamily={roleFamily} /> : null}

      {e.question ? (
        <div className="rounded-lg bg-[#EEF2FF] px-4 py-3 flex flex-col gap-1">
          <h4 className="m-0 text-xs font-semibold text-brand">Ask the company</h4>
          <p className="m-0 text-sm text-body">{e.question}</p>
        </div>
      ) : null}
    </section>
  );
}
