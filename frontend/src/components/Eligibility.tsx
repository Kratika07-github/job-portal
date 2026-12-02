import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { setCompanyEligibility, type CompanyMemory, type JobEligibility } from "../api";
import { ELIGIBILITY, formatDate } from "../lib/format";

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

function CompanyAnswer({ jobId, memory }: { jobId: number; memory: CompanyMemory | null | undefined }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const m = useMutation({
    mutationFn: (answer: "yes" | "no" | null) => setCompanyEligibility(jobId, answer, note),
    onSuccess: () => {
      setOpen(false);
      setNote("");
      qc.invalidateQueries({ queryKey: ["job"] });
      qc.invalidateQueries({ queryKey: ["jobs"] });
    },
  });
  const btn = "min-h-9 px-3 rounded-lg border text-sm font-semibold cursor-pointer disabled:opacity-60";
  return (
    <div className="rounded-lg border border-line px-4 py-3 flex flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="m-0 text-xs font-semibold text-muted">What the company told us</h4>
        {!open ? (
          <button type="button" onClick={() => setOpen(true)} className="text-xs font-semibold text-brand bg-transparent border-0 p-0 cursor-pointer">
            {memory ? "change" : "record an answer"}
          </button>
        ) : null}
      </div>
      {memory ? (
        <p className="m-0 text-sm text-body">
          {memory.answer === "yes" ? "India delivery is OK" : "No delivery from India"}
          {memory.at ? ` · ${formatDate(memory.at)}` : ""}
          {memory.note ? ` · ${memory.note}` : ""}
          <span className="text-xs text-muted"> (applies to every job of this company)</span>
        </p>
      ) : !open ? (
        <p className="m-0 text-xs text-muted">Nothing yet. After talking to the company, record their answer here.</p>
      ) : null}
      {open ? (
        <div className="flex flex-col gap-2">
          <input
            value={note}
            onChange={(ev) => setNote(ev.target.value)}
            maxLength={500}
            placeholder="Note (who said it, how): no personal data"
            className="min-h-9 px-3 border border-[#D0D5DD] rounded-lg text-sm"
          />
          <div className="flex flex-wrap gap-2">
            <button type="button" disabled={m.isPending} onClick={() => m.mutate("yes")} className={`${btn} border-[#11692F] text-[#11692F] bg-white`}>
              India delivery OK
            </button>
            <button type="button" disabled={m.isPending} onClick={() => m.mutate("no")} className={`${btn} border-[#B42318] text-[#B42318] bg-white`}>
              No India delivery
            </button>
            {memory ? (
              <button type="button" disabled={m.isPending} onClick={() => m.mutate(null)} className={`${btn} border-[#D0D5DD] text-body bg-white`}>
                Forget the answer
              </button>
            ) : null}
            <button type="button" onClick={() => setOpen(false)} className="text-sm text-muted bg-transparent border-0 cursor-pointer">
              Cancel
            </button>
          </div>
          {m.error ? <p className="m-0 text-xs text-[#B42318]">Not saved: {String((m.error as Error).message)}</p> : null}
        </div>
      ) : null}
      {m.data ? <p className="m-0 text-xs text-muted">Saved. {m.data.jobs} jobs of this company re-checked, {m.data.changed} changed label.</p> : null}
    </div>
  );
}

export default function EligibilityBlock({ e, jobId }: { e: JobEligibility | null | undefined; jobId?: number }) {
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

      {jobId ? <CompanyAnswer jobId={jobId} memory={e.company_memory} /> : null}

      {e.question ? (
        <div className="rounded-lg bg-[#EEF2FF] px-4 py-3 flex flex-col gap-1">
          <h4 className="m-0 text-xs font-semibold text-brand">Ask the company</h4>
          <p className="m-0 text-sm text-body">{e.question}</p>
        </div>
      ) : null}
    </section>
  );
}
