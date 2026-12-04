import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { fetchQuality, runQuality, type QualityGate } from "../api";
import { Card, ErrorBox, Loading, PageHeader, SubHeader } from "../components/ui";
import { formatDateTime } from "../lib/format";

// Quality gates (plan section 10): "proposed thresholds ... must be measured, not assumed". Admins only.
// Shown in plain words: what each check means, what the result means now, what to do. Developer details are folded.

type Plain = { title: string; what: string; good: string; bad: string; todo?: string };
const PLAIN: Record<string, Plain> = {
  structured_output: {
    title: "Job details saved in the right format",
    what: "Every job we read is saved with fixed fields (skill area, remote/on-site, contract...). This checks none is broken or missing.",
    good: "All saved job details are complete and in the right format.",
    bad: "Some saved job details are broken. Pages and filters can show them wrongly.",
    todo: "Developers: open the example jobs below and fix the rule that saved them.",
  },
  evidence: {
    title: "Every important fact shows where it came from",
    what: "When we say a job is remote, contract, pays $70/hr or is US-only, we keep the exact line from the post (or the job site's own field) so anyone can check it.",
    good: "Every important fact can be traced back to the job post.",
    bad: "Some facts were saved without the line they came from, so nobody can check them.",
    todo: "Developers: open the example jobs below; the list says which fact has no line.",
  },
  external_actions: {
    title: "Nothing is sent outside without permission",
    what: "The system reads job sites, but must never post, email or upload anything on its own. The code is checked for that.",
    good: "Nothing is sent outside the system without permission.",
    bad: "Some code can send something outside without permission. Fix before deploying.",
  },
  connector_recovery: {
    title: "Job sites come back after a failed fetch",
    what: "Sometimes fetching from a job site fails (site slow, too many requests). This checks the next try within 24 hours worked.",
    good: "Failed fetches fix themselves within a day.",
    bad: "Too many job sites stay broken after a failed fetch.",
    todo: "Check the job sites named below on the Sources page.",
  },
  forecast_accuracy: {
    title: "How good the demand forecast was",
    what: "Each week we guess next week's demand. Later we compare the guess with what really happened. Only tracked, no pass or fail.",
    good: "Tracked.",
    bad: "Tracked.",
  },
  duplicates: {
    title: "Same job posted twice is recognised",
    what: "One job is often posted on several sites. We should show it once. Checked against jobs the team marked by hand.",
    good: "Duplicates are recognised well.",
    bad: "Too many duplicates are missed.",
  },
  offshore_precision: {
    title: "“Can be done from India” is right",
    what: "When we say a job can be done from India, how often that is really true. Checked against jobs the team marked by hand.",
    good: "Our “can be done from India” label is right.",
    bad: "Too many jobs are wrongly called possible from India.",
  },
  restricted_recall: {
    title: "Jobs that cannot be done from India are caught",
    what: "Jobs that need a US citizen, a visa or presence in one country must be caught. Checked against jobs the team marked by hand.",
    good: "Restricted jobs are caught.",
    bad: "Too many restricted jobs are missed.",
  },
};

const STATUS: Record<QualityGate["status"], { label: string; icon: string; cls: string }> = {
  pass: { label: "OK", icon: "✓", cls: "bg-success-soft text-success" },
  fail: { label: "Needs fixing", icon: "✕", cls: "bg-danger-soft text-danger" },
  info: { label: "Tracked only", icon: "i", cls: "bg-line-soft text-body" },
  needs_labels: { label: "Not measured yet", icon: "…", cls: "bg-warning-soft text-warning" },
};

const FACT: Record<string, string> = {
  commercial: "pay", role_family: "skill area", work_model: "remote / on-site", engagement: "contract / full-time",
  positions_explicit: "number of positions", eligible_countries: "countries", "mandatory skill": "must-have skill",
};
const fact = (f: string) => FACT[f] ?? f.replace(/^restriction /, "restriction: ").replace(/_/g, " ");

function value(g: QualityGate) {
  if (g.value == null) return "—";
  return g.unit === "%" ? `${g.value}%` : `${g.value} ${g.unit}`;
}
function target(g: QualityGate) {
  if (g.target == null) return "tracked";
  if (g.key === "external_actions") return "0";
  return g.key === "evidence" ? "100%" : `${g.target}% or more`;
}

function Result({ g }: { g: QualityGate }) {
  const p = PLAIN[g.key];
  const d = g.detail as Record<string, any>;
  if (g.status === "needs_labels")
    return <p className="m-0 text-sm">Not measured yet: the team first has to check about 500 jobs by hand once (a “golden” sample). After that it is measured automatically.</p>;
  if (g.key === "forecast_accuracy") {
    const weeks = Number(g.value ?? 0);
    return <p className="m-0 text-sm">{weeks ? `${weeks} past weeks compared.` : "No week to compare yet: the forecast is still collecting data."} The numbers are on Demand outlook.</p>;
  }
  if (g.key === "external_actions")
    return <p className="m-0 text-sm">{g.status === "pass" ? p.good : `${g.value} place(s) in the code can send something outside without permission. ${p.bad}`}</p>;
  if (g.key === "connector_recovery") {
    const srcs = (d.not_recovered_sources ?? []) as string[];
    return (
      <p className="m-0 text-sm">
        {d.failed_runs ?? 0} failed fetches in the last 14 days, {d.recovered ?? 0} worked again within a day ({value(g)}, target {target(g)}).{" "}
        {srcs.length ? <>Still not working: {srcs.join(", ")} — see <Link to="/sources" className="text-brand">Sources</Link>.</> : p.good}
      </p>
    );
  }
  const bad = g.sample != null && g.value != null ? Math.round(g.sample * (100 - Number(g.value)) / 100) : null;
  return (
    <p className="m-0 text-sm">
      {g.status === "pass" ? p?.good : p?.bad}{" "}
      {bad != null ? <span className="text-muted">({value(g)} of the newest {g.sample!.toLocaleString()} records are fine{bad ? `, about ${bad.toLocaleString()} are not` : ""}; target {target(g)}.)</span> : null}
    </p>
  );
}

function Detail({ g }: { g: QualityGate }) {
  const d = g.detail as Record<string, any>;
  if (g.key === "structured_output" || g.key === "evidence") {
    const ex = (d.examples ?? []) as { job_id: number; problems?: string[]; missing?: string[]; agent?: number }[];
    if (!ex.length) return null;
    return (
      <details className="text-xs">
        <summary className="cursor-pointer text-body">Example jobs (for developers)</summary>
        <ul className="m-0 mt-1 pl-5 flex flex-col gap-0.5">
          {ex.map((e, i) => (
            <li key={i}>
              <Link to={`/jobs/${e.job_id}`} className="text-brand">job {e.job_id}</Link>
              {e.problems ? `: ${e.problems.join(", ")}` : `: no source line for ${(e.missing ?? []).map(fact).join(", ")}`}
              {e.agent === 3 ? " (India check)" : ""}
            </li>
          ))}
        </ul>
      </details>
    );
  }
  if (g.key === "external_actions") {
    const files = (d.files ?? []) as { file: string; why: string }[];
    return (
      <details className="text-xs">
        <summary className="cursor-pointer text-body">{files.length} code files talk to outside sites (for developers): why each is allowed</summary>
        <ul className="m-0 mt-1 pl-5 flex flex-col gap-0.5">
          {files.map((f) => (
            <li key={f.file} className={f.why.startsWith("NOT ALLOWED") ? "text-danger font-semibold" : "text-muted"}>
              {f.file}: {f.why}
            </li>
          ))}
        </ul>
      </details>
    );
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
        title="Quality scorecard"
        subtitle={r ? `Checks that the system works the way it should. Last checked ${formatDateTime(r.at)} · checked again every week` : "Checks that the system works the way it should."}
        action={
          <button
            type="button"
            disabled={run.isPending}
            onClick={() => run.mutate()}
            className="min-h-10 px-3.5 rounded-lg text-sm font-semibold bg-white border border-line-strong disabled:opacity-50"
          >
            {run.isPending ? "Checking…" : "Check now"}
          </button>
        }
      />
      {q.isError ? <ErrorBox error={q.error} /> : null}
      {run.isError ? <ErrorBox error={run.error} /> : null}
      {q.isLoading ? <Loading /> : null}
      {q.data && !r ? (
        <Card>
          <p className="m-0 text-sm text-muted">Not checked yet. Click “Check now” (it also runs every week).</p>
        </Card>
      ) : null}
      {r ? (
        <>
          <p className={`m-0 px-4 py-3 rounded-lg text-sm font-semibold ${r.failed ? STATUS.fail.cls : STATUS.pass.cls}`}>
            {r.passed} OK · {r.failed} need{r.failed === 1 ? "s" : ""} fixing · {r.needs_labels} not measured yet (waiting for the team to check jobs by hand)
          </p>
          <div className="flex flex-col gap-3">
            {r.gates.map((g) => {
              const s = STATUS[g.status];
              const p = PLAIN[g.key];
              return (
                <Card key={g.key} className="flex flex-col gap-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h2 className="m-0 font-display text-base font-semibold">{p?.title ?? g.title}</h2>
                    <span className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-semibold ${s.cls}`}>
                      <span aria-hidden="true">{s.icon}</span>
                      {s.label}
                    </span>
                  </div>
                  <p className="m-0 text-[13px] text-muted">{p?.what ?? g.how}</p>
                  <Result g={g} />
                  {g.status === "fail" && p?.todo ? <p className="m-0 text-sm"><span className="font-semibold">What to do: </span>{p.todo}</p> : null}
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
