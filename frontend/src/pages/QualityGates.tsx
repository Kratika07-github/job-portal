import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { fetchQuality, runQuality, type QualityGate } from "../api";
import { Card, ErrorBox, Loading, PageHeader, SubHeader } from "../components/ui";
import { formatDateTime } from "../lib/format";

// Quality gates (plan section 10): "proposed thresholds ... must be measured, not assumed". Admins only.

const STATUS: Record<QualityGate["status"], { label: string; icon: string; cls: string }> = {
  pass: { label: "Pass", icon: "✓", cls: "bg-[#E7F6EC] text-[#11692F]" },
  fail: { label: "Fail", icon: "✕", cls: "bg-[#FEF3F2] text-[#B42318]" },
  info: { label: "Tracked", icon: "i", cls: "bg-[#F2F4F7] text-body" },
  needs_labels: { label: "Needs team labels", icon: "…", cls: "bg-[#FFF4E5] text-[#7A4B00]" },
};

function value(g: QualityGate) {
  if (g.value == null) return "—";
  return g.unit === "%" ? `${g.value}%` : `${g.value} ${g.unit}`;
}
function target(g: QualityGate) {
  if (g.target == null) return "tracked";
  if (g.key === "external_actions") return "0 unknown";
  return g.key === "evidence" ? "100%" : `≥ ${g.target}%`;
}

function Detail({ g }: { g: QualityGate }) {
  const d = g.detail as Record<string, any>;
  if (g.key === "structured_output" || g.key === "evidence") {
    const ex = (d.examples ?? []) as { job_id: number; problems?: string[]; missing?: string[]; agent?: number }[];
    if (!ex.length) return null;
    return (
      <ul className="m-0 pl-5 text-xs flex flex-col gap-0.5">
        {ex.map((e, i) => (
          <li key={i}>
            <Link to={`/jobs/${e.job_id}`} className="text-brand">job {e.job_id}</Link>
            {e.agent === 3 ? " (Agent 3)" : " (Agent 2)"}: {(e.problems ?? e.missing ?? []).join(", ")}
          </li>
        ))}
      </ul>
    );
  }
  if (g.key === "external_actions") {
    const files = (d.files ?? []) as { file: string; why: string }[];
    return (
      <details className="text-xs">
        <summary className="cursor-pointer text-body">{files.length} files reach outside the database: see why each is allowed</summary>
        <ul className="m-0 mt-1 pl-5 flex flex-col gap-0.5">
          {files.map((f) => (
            <li key={f.file} className={f.why.startsWith("NOT ALLOWED") ? "text-[#B42318] font-semibold" : "text-muted"}>
              {f.file}: {f.why}
            </li>
          ))}
        </ul>
      </details>
    );
  }
  if (g.key === "connector_recovery") {
    const srcs = (d.not_recovered_sources ?? []) as string[];
    return (
      <p className="m-0 text-xs text-muted">
        {d.failed_runs ?? 0} failed runs judged, {d.recovered ?? 0} recovered within 24 h
        {srcs.length ? `. Not recovered: ${srcs.join(", ")} (see Sources)` : ""}
      </p>
    );
  }
  if (g.key === "forecast_accuracy") {
    return <p className="m-0 text-xs text-muted">Weekly forecast: {String(d.forecast_status ?? "not run yet")}. See Demand outlook for the numbers.</p>;
  }
  return null;
}

export default function QualityGates({ embedded = false }: { embedded?: boolean } = {}) {
  const Header = embedded ? SubHeader : PageHeader;
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["quality"], queryFn: fetchQuality });
  const run = useMutation({ mutationFn: runQuality, onSuccess: () => qc.invalidateQueries({ queryKey: ["quality"] }) });
  const r = q.data?.report;
  return (
    <>
      <Header
        title="Quality gates"
        subtitle={r ? `Measured ${formatDateTime(r.at)} on the newest ${r.sample.toLocaleString()} records · every week after a fetch` : "Plan section 10: measured, not assumed"}
        action={
          <button
            type="button"
            disabled={run.isPending}
            onClick={() => run.mutate()}
            className="min-h-10 px-3.5 rounded-lg text-sm font-semibold bg-white border border-[#D0D5DD] disabled:opacity-50"
          >
            {run.isPending ? "Measuring…" : "Measure now"}
          </button>
        }
      />
      {q.isError ? <ErrorBox error={q.error} /> : null}
      {run.isError ? <ErrorBox error={run.error} /> : null}
      {q.isLoading ? <Loading /> : null}
      {q.data && !r ? (
        <Card>
          <p className="m-0 text-sm text-muted">Not measured yet. Click “Measure now” (it also runs every week after a fetch).</p>
        </Card>
      ) : null}
      {r ? (
        <>
          <p className={`m-0 px-4 py-3 rounded-lg text-sm font-semibold ${r.failed ? STATUS.fail.cls : STATUS.pass.cls}`}>
            {r.passed} pass · {r.failed} fail · {r.needs_labels} waiting for team labels
          </p>
          <div className="flex flex-col gap-3">
            {r.gates.map((g) => {
              const s = STATUS[g.status];
              return (
                <Card key={g.key} className="flex flex-col gap-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h2 className="m-0 font-display text-base font-semibold">{g.title}</h2>
                    <span className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-semibold ${s.cls}`}>
                      <span aria-hidden="true">{s.icon}</span>
                      {s.label}
                    </span>
                  </div>
                  <p className="m-0 text-sm">
                    <span className="font-display text-2xl font-semibold tabular-nums mr-2">{value(g)}</span>
                    <span className="text-muted">target {target(g)}{g.sample != null ? ` · ${g.sample.toLocaleString()} checked` : ""}</span>
                  </p>
                  {g.how ? <p className="m-0 text-xs text-muted">{g.how}</p> : null}
                  <Detail g={g} />
                </Card>
              );
            })}
          </div>
        </>
      ) : null}
    </>
  );
}
