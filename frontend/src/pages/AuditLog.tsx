import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { fetchAudit, type AuditEntry } from "../api";
import { Card, ErrorBox, Loading, PageHeader } from "../components/ui";
import { formatDateTime } from "../lib/format";

// Audit log (plan section 8): who changed what, when. Admins only, read only.

const ACTION_LABELS: Record<string, string> = {
  "user.signup": "Signed up",
  "user.login": "Signed in",
  "user.login_failed": "Wrong password",
  "user.password_reset": "Password reset",
  "requirement.created": "Requirement added",
  "requirement.edited": "Requirement corrected",
  "requirement.status": "Requirement status",
  "opportunity.status": "Opportunity status",
  "sales_step.added": "Sales step added",
  "eligibility.answer": "Company answer (India delivery)",
  "source.updated": "Source changed",
  "source.board_added": "Board added",
  "fetch.started": "Fetch started by hand",
  "fetch.stopped": "Fetch stopped",
  "fetch.auto": "Automatic fetch",
  "reports.run": "Report saved by hand",
  "reports.started": "Reports started",
  "company.merged": "Company names joined",
  "company.separated": "Company names kept apart",
  "company.scan": "Company check run",
  "quality.run": "Quality gates measured",
};
const GROUPS = [
  { value: "", label: "All actions" },
  { value: "requirement", label: "Requirements" },
  { value: "opportunity", label: "Opportunity status" },
  { value: "sales_step", label: "Sales steps" },
  { value: "eligibility", label: "Company answers" },
  { value: "source", label: "Sources" },
  { value: "user", label: "Sign-ins and accounts" },
  { value: "fetch", label: "Fetches" },
  { value: "company", label: "Company names" },
];

// Why a filter can be empty (only changes are logged; the server's own work only for fetches).
const EMPTY: Record<string, string> = {
  fetch: "No fetches logged yet. Automatic fetches are logged from now on while the scheduler runs (on the server, not on a laptop with SCHEDULER_ENABLED=false); a fetch started with the “Fetch latest jobs” button is logged too.",
  requirement: "No requirement was added or changed yet.",
  opportunity: "No opportunity status was changed yet.",
  sales_step: "No sales step was added yet (Opportunities page).",
  eligibility: "No company answer about India delivery was recorded yet.",
  source: "No source was changed yet.",
  company: "No company names were joined or kept apart yet.",
};

const show = (v: unknown) =>
  v == null || v === "" ? "—" : Array.isArray(v) ? v.join(", ") || "—" : typeof v === "object" ? JSON.stringify(v) : String(v);

function Changes({ e }: { e: AuditEntry }) {
  const entries = Object.entries(e.changes ?? {});
  if (!entries.length) return null;
  return (
    <ul className="m-0 p-0 list-none flex flex-col gap-0.5 text-xs">
      {entries.map(([field, [before, after]]) => (
        <li key={field}>
          <span className="text-muted">{field.replace(/_/g, " ")}: </span>
          {before == null ? (
            <span className="font-semibold">{show(after)}</span>
          ) : (
            <>
              <span className="line-through text-muted">{show(before)}</span> → <span className="font-semibold">{show(after)}</span>
            </>
          )}
        </li>
      ))}
    </ul>
  );
}

export default function AuditLog() {
  const [action, setAction] = useState("");
  const [entityId, setEntityId] = useState("");
  const [page, setPage] = useState(1);
  const q = useQuery({
    queryKey: ["audit", { action, entityId, page }],
    queryFn: () => fetchAudit({ action, entityId: entityId.trim() || undefined, page }),
    placeholderData: keepPreviousData,
  });
  const d = q.data;
  const field = "min-h-11 box-border px-3 border border-line-strong rounded-lg text-sm bg-white";
  return (
    <>
      <PageHeader title="Audit log" subtitle="Who changed what, and when. Sign-ins, requirements, opportunity status, sales steps, company answers, sources." />
      <section aria-label="Filters" className="bg-white border border-line rounded-xl p-4 flex flex-wrap items-end gap-4">
        <div className="flex-[1_1_200px] flex flex-col gap-1.5">
          <label htmlFor="aa" className="text-[13px] font-medium text-body">What</label>
          <select id="aa" value={action} onChange={(e) => { setAction(e.target.value); setPage(1); }} className={field}>
            {GROUPS.map((g) => (
              <option key={g.value} value={g.value}>
                {g.label}
              </option>
            ))}
          </select>
        </div>
        <div className="flex-[1_1_200px] flex flex-col gap-1.5">
          <label htmlFor="ae" className="text-[13px] font-medium text-body">Record id (e.g. a requirement number)</label>
          <input id="ae" value={entityId} onChange={(e) => { setEntityId(e.target.value); setPage(1); }} className={field} />
        </div>
      </section>
      {q.isError ? <ErrorBox error={q.error} /> : null}
      {q.isLoading ? <Loading /> : null}
      {d ? (
        <Card className="p-0 overflow-hidden">
          <p className="m-0 px-5 pt-4 text-xs text-muted">{d.total.toLocaleString()} entries · newest first</p>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[860px] border-collapse text-sm">
              <thead>
                <tr className="text-left text-muted text-xs uppercase tracking-wide">
                  <th scope="col" className="px-5 py-2.5 font-semibold">When</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Who</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">What</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Record</th>
                  <th scope="col" className="pl-3 pr-5 py-2.5 font-semibold">Change</th>
                </tr>
              </thead>
              <tbody>
                {d.items.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-5 py-4 text-muted">{(entityId ? null : EMPTY[action]) ?? "Nothing logged for this filter yet."}</td>
                  </tr>
                ) : null}
                {d.items.map((e) => (
                  <tr key={e.id} className="border-t border-line-soft align-top">
                    <td className="px-5 py-2.5 whitespace-nowrap">{formatDateTime(e.at)}</td>
                    <td className="px-3 py-2.5">{e.user_name ?? e.user_email ?? <span className="text-muted">—</span>}</td>
                    <td className="px-3 py-2.5 whitespace-nowrap">{ACTION_LABELS[e.action] ?? e.action}</td>
                    <td className="px-3 py-2.5 whitespace-nowrap text-body">
                      {e.entity_type ? `${e.entity_type.replace(/_/g, " ")}${e.entity_id ? ` ${e.entity_id}` : ""}` : "—"}
                    </td>
                    <td className="pl-3 pr-5 py-2.5">
                      <Changes e={e} />
                      {e.note ? <span className="block text-xs text-muted">{e.note}</span> : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {d.pages > 1 ? (
            <nav aria-label="Pages" className="flex items-center justify-between px-5 py-3 border-t border-line-soft text-sm">
              <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)} className="min-h-10 px-3.5 rounded-lg border border-line-strong bg-white font-semibold disabled:opacity-40">
                Previous
              </button>
              <span className="text-muted">
                Page {page} of {d.pages}
              </span>
              <button type="button" disabled={page >= d.pages} onClick={() => setPage(page + 1)} className="min-h-10 px-3.5 rounded-lg border border-line-strong bg-white font-semibold disabled:opacity-40">
                Next
              </button>
            </nav>
          ) : null}
        </Card>
      ) : null}
    </>
  );
}
