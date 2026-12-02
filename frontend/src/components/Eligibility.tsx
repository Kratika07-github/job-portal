import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { setCompanyEligibility, type CompanyMemory, type JobEligibility } from "../api";
import { ELIGIBILITY, formatDate } from "../lib/format";
import { eligibilityTone } from "../lib/labels";
import { Badge, Button, Card, Icon, inputCls, type IconName } from "./kit";

/**
 * Agent 3 (Offshore Feasibility): can Ziventra supply this job from India? The label, why, the lines of the post
 * behind each check, and what to ask the company. Rules only: "Restricted" needs a written restriction.
 */

export function EligibilityBadge({ label, title }: { label: string | null | undefined; title?: boolean }) {
  if (!label) return null;
  return (
    <Badge tone={eligibilityTone(label)} dot title={title === false ? undefined : ELIGIBILITY[label]?.hint}>
      {label}
    </Badge>
  );
}

const CHECK_NAMES: Record<string, string> = { geography: "Location", engagement: "Engagement", legal: "Legal" };
const STATUS: Record<string, { text: string; mark: IconName; cls: string }> = {
  confirmed_yes: { text: "Yes", mark: "check", cls: "bg-success-soft text-success" },
  confirmed_no: { text: "No", mark: "close", cls: "bg-danger-soft text-danger" },
  conflicting_evidence: { text: "Mixed signals", mark: "alert", cls: "bg-warning-soft text-warning" },
  review: { text: "Needs review", mark: "alert", cls: "bg-warning-soft text-warning" },
  unknown: { text: "Not stated", mark: "info", cls: "bg-[#F0ECE6] text-muted" },
};

function Lines({ lines }: { lines: string[] }) {
  const [open, setOpen] = useState(false);
  if (!lines.length) return null;
  const cut = (l: string) => (l.length > 240 ? `${l.slice(0, 240)}…` : l);
  const shown = open ? lines : lines.slice(0, 1);
  return (
    <div className="flex flex-col gap-1 mt-1">
      {shown.map((l) => (
        <q key={l} className="block text-[13px] leading-snug text-muted pl-3 border-l-2 border-line-strong">{cut(l)}</q>
      ))}
      {lines.length > 1 ? (
        <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="self-start text-xs font-semibold text-brand bg-transparent border-0 p-0 min-h-6 cursor-pointer">
          {open ? "Show less" : `Show ${lines.length - 1} more`}
        </button>
      ) : null}
    </div>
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
  return (
    <div className="rounded-xl bg-[#F7F4F0] border border-line px-4 py-3 flex flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="m-0 text-xs font-bold uppercase tracking-wide text-muted">What the company told us</h4>
        {!open ? (
          <button type="button" onClick={() => setOpen(true)} className="text-xs font-semibold text-brand bg-transparent border-0 p-0 min-h-6 cursor-pointer">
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
            aria-label="Note about the company's answer"
            className={inputCls}
          />
          <p className="m-0 text-xs text-muted">This answer re-checks every job of this company.</p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="primary" icon="check" disabled={m.isPending} onClick={() => m.mutate("yes")}>India delivery OK</Button>
            <Button size="sm" variant="danger" icon="close" disabled={m.isPending} onClick={() => m.mutate("no")}>No India delivery</Button>
            {memory ? <Button size="sm" disabled={m.isPending} onClick={() => m.mutate(null)}>Forget the answer</Button> : null}
            <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
          </div>
          {m.error ? <p role="alert" className="m-0 text-xs text-danger">Not saved: {String((m.error as Error).message)}</p> : null}
        </div>
      ) : null}
      {m.data ? <p className="m-0 text-xs text-muted">Saved. {m.data.jobs} jobs of this company re-checked, {m.data.changed} changed label.</p> : null}
    </div>
  );
}

export default function EligibilityBlock({ e, jobId }: { e: JobEligibility | null | undefined; jobId?: number }) {
  if (!e) {
    return (
      <Card className="flex flex-col gap-2 border-dashed">
        <h2 className="m-0 text-base font-bold">Can we deliver this from India?</h2>
        <p className="m-0 text-sm text-muted">Not checked yet. New jobs are checked after each fetch.</p>
      </Card>
    );
  }
  const style = ELIGIBILITY[e.label];
  return (
    <Card padded={false} as="section" aria-labelledby="eligibility-title" className="overflow-hidden">
      <div className="px-5 sm:px-6 py-4 flex flex-wrap items-center justify-between gap-3 border-b border-line">
        <h2 id="eligibility-title" className="m-0 text-base font-bold">Can we deliver this from India?</h2>
        <EligibilityBadge label={e.label} title={false} />
      </div>
      <div className="px-5 sm:px-6 py-4 flex flex-col gap-4">
        {style ? <p className="m-0 text-sm text-body">{style.hint}{e.india_based ? " The job itself is located in India." : ""}</p> : null}
        <ul className="m-0 p-0 list-none flex flex-col gap-3">
          {e.checks.map((c) => {
            const st = STATUS[c.status ?? "unknown"] ?? STATUS.unknown;
            return (
              <li key={c.name} className="flex gap-3">
                <span className={`w-7 h-7 shrink-0 rounded-lg flex items-center justify-center ${st.cls}`}><Icon name={st.mark} size={15} /></span>
                <div className="min-w-0 flex-1">
                  <div className="text-sm"><strong className="text-ink">{CHECK_NAMES[c.name] ?? c.name}</strong> <span className="text-muted">· {st.text}</span></div>
                  <Lines lines={[...c.lines, ...c.notes]} />
                </div>
              </li>
            );
          })}
        </ul>
        {e.reasons.length ? (
          <div className="flex flex-col gap-1">
            <h3 className="m-0 text-xs font-bold uppercase tracking-wide text-muted">Why this label</h3>
            <ul className="m-0 pl-4 flex flex-col gap-0.5">
              {e.reasons.map((r) => <li key={r} className="text-sm text-body break-words">{r.length > 240 ? `${r.slice(0, 240)}…` : r}</li>)}
            </ul>
          </div>
        ) : null}
        {e.notes.length ? (
          <div className="flex flex-col gap-1">
            <h3 className="m-0 text-xs font-bold uppercase tracking-wide text-muted">Notes (travel, time zone, rate)</h3>
            <ul className="m-0 pl-4 flex flex-col gap-0.5">{e.notes.map((n) => <li key={n} className="text-sm text-body">{n}</li>)}</ul>
          </div>
        ) : null}
        {e.question ? (
          <div className="rounded-xl bg-brand-soft px-4 py-3 flex gap-3">
            <Icon name="info" size={18} className="text-brand mt-0.5" />
            <div><h3 className="m-0 text-xs font-bold uppercase tracking-wide text-brand-dark">Ask the company</h3><p className="m-0 mt-0.5 text-sm text-body">{e.question}</p></div>
          </div>
        ) : null}
        {jobId ? <CompanyAnswer jobId={jobId} memory={e.company_memory} /> : null}
        <p className="m-0 text-xs text-muted">Checked by our rules{e.version ? ` (v${e.version})` : ""}{e.assessed_at ? ` on ${formatDate(e.assessed_at)}` : ""}.</p>
      </div>
    </Card>
  );
}
