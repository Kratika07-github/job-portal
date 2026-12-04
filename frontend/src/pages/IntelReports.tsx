import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  fetchIntelReport,
  fetchIntelReports,
  intelReportCsvUrl,
  runIntelReports,
  type IntelHeadline,
  type IntelReportPart,
} from "../api";
import { ErrorBox, Loading, PageHeader, SectionTitle, SubHeader } from "../components/ui";
import { formatDateTime } from "../lib/format";

/** Job Intelligence report (Agent 2, admins only), in plain words: how well job posts are read (accuracy), how many
 * were read (coverage), why some details are empty, and - folded, for developers - the lists to improve the rules. */

const TARGET = 95;
const SHOWN = 15; // rows per table on the page; the CSV has every saved row

type Column = { key: string; label: string; align?: "right" };

const TABLES: { key: string; title: string; hint: string; columns: Column[] }[] = [
  {
    key: "unknown_skills",
    title: "Words that may be new skills",
    hint: "Seen often in tech job posts but not in our skill list yet. Real skills get added to the list (ontology.py); the rest is ignored.",
    columns: [{ key: "term", label: "Term" }, { key: "companies", label: "Companies", align: "right" },
      { key: "tech_docs", label: "Tech posts", align: "right" }, { key: "other_docs", label: "Other posts", align: "right" }],
  },
  {
    key: "unparsed_money",
    title: "Pay written in a way we could not read",
    hint: "Posts that mention money but no pay rate was picked up, grouped by how it is written (digits shown as 9). Bonuses and fees can be ignored.",
    columns: [{ key: "shape", label: "Format" }, { key: "jobs", label: "Jobs", align: "right" }, { key: "example", label: "Example" }],
  },
  {
    key: "unknown_titles",
    title: "Job titles without a skill area",
    hint: "Common titles we could not put in a skill area (Java, Salesforce, QA...). Non-tech titles here are fine.",
    columns: [{ key: "title", label: "Title" }, { key: "n", label: "Jobs", align: "right" },
      { key: "example_company", label: "Example company" }],
  },
  {
    key: "accuracy",
    title: "Jobs we read wrong",
    hint: "What the job site itself says vs what we read, for the jobs used in the accuracy check.",
    columns: [{ key: "check", label: "Check" }, { key: "field", label: "Field" }, { key: "title", label: "Job title" },
      { key: "truth", label: "Job site says" }, { key: "predicted", label: "We read" }],
  },
];

const FIELD_LABELS: Record<string, string> = {
  role_family: "Skill area", is_tech: "Tech or not", seniority: "Seniority", work_model: "Remote / on-site", engagement: "Contract / full-time",
};

function pct(v: number | null | undefined): string {
  return v === null || v === undefined ? "–" : `${v}%`;
}

function Delta({ now, before }: { now: number | null | undefined; before: number | null | undefined }) {
  if (now === null || now === undefined || before === null || before === undefined) return null;
  const d = Math.round((now - before) * 10) / 10;
  if (d === 0) return <span className="text-xs text-muted">same as last check</span>;
  const up = d > 0;
  return (
    <span className={`text-xs font-semibold ${up ? "text-success" : "text-danger"}`}>
      {up ? "▲" : "▼"} {Math.abs(d)} points <span className="sr-only">{up ? "up" : "down"} since the last check</span>
    </span>
  );
}

function AccuracyCard({ label, help, k, now, before }: { label: string; help: string; k: keyof IntelHeadline; now: IntelHeadline; before?: IntelHeadline }) {
  const v = now[k];
  const below = v !== null && v < TARGET;
  return (
    <div className="bg-white border border-line rounded-xl p-5 flex flex-col gap-2">
      <span className="text-[13px] text-ink font-semibold">{label}</span>
      <span className="text-xs text-muted">{help}</span>
      <span className="font-display text-[32px] font-semibold leading-none">{pct(v)}</span>
      <span className="flex flex-wrap items-center gap-2">
        <Delta now={v} before={before?.[k]} />
        <span className={`text-xs ${below ? "text-warning" : "text-muted"}`}>target {TARGET}%</span>
      </span>
    </div>
  );
}

function DataTable({ part, table, reportId }: { part?: IntelReportPart; table: (typeof TABLES)[number]; reportId: number }) {
  const [all, setAll] = useState(false);
  const rows = part?.rows ?? [];
  const shown = all ? rows : rows.slice(0, SHOWN);
  return (
    <section aria-labelledby={`t-${table.key}`} className="bg-white border border-line rounded-xl overflow-hidden">
      <div className="flex flex-wrap items-start justify-between gap-3 px-5 pt-5 pb-3">
        <div className="flex flex-col gap-1 min-w-0">
          <SectionTitle id={`t-${table.key}`}>{table.title}</SectionTitle>
          <p className="m-0 text-[13px] text-muted">{table.hint}</p>
        </div>
        {rows.length ? (
          <a
            href={intelReportCsvUrl(reportId, table.key)}
            className="shrink-0 inline-flex items-center min-h-9 px-3 rounded-lg border border-line text-sm font-semibold text-body no-underline hover:bg-canvas"
          >
            Download CSV
          </a>
        ) : null}
      </div>
      <div className="relative overflow-x-auto">
        <table className="w-full min-w-[640px] border-collapse text-sm">
          <thead>
            <tr className="text-left text-muted text-xs uppercase tracking-wide">
              {table.columns.map((c) => (
                <th key={c.key} scope="col" className={`px-5 py-2.5 font-semibold ${c.align === "right" ? "text-right" : ""}`}>
                  {c.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((r, i) => (
              <tr key={i} className="border-t border-line-soft align-top">
                {table.columns.map((c) => (
                  <td key={c.key} className={`px-5 py-2.5 text-body ${c.align === "right" ? "text-right tabular-nums" : "break-words max-w-[420px]"}`}>
                    {(r[c.key] ?? "").toString().slice(0, 160) || "–"}
                  </td>
                ))}
              </tr>
            ))}
            {rows.length === 0 ? (
              <tr>
                <td colSpan={table.columns.length} className="px-5 py-6 text-center text-muted">Nothing found in this check.</td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
      {rows.length > SHOWN ? (
        <div className="px-5 py-3 border-t border-line-soft flex flex-wrap items-center justify-between gap-2 text-[13px] text-muted">
          <span>
            Showing {shown.length} of {rows.length} saved rows{part && part.total > rows.length ? ` (${part.total} found)` : ""}.
          </span>
          <button type="button" onClick={() => setAll((a) => !a)} className="p-0 bg-transparent border-0 text-sm font-semibold text-brand cursor-pointer hover:underline">
            {all ? "Show fewer" : "Show all"}
          </button>
        </div>
      ) : null}
    </section>
  );
}

export default function IntelReports({ embedded = false }: { embedded?: boolean } = {}) {
  const Header = embedded ? SubHeader : PageHeader;
  const qc = useQueryClient();
  const [picked, setPicked] = useState<number | null>(null);
  const list = useQuery({
    queryKey: ["intel-reports"],
    queryFn: fetchIntelReports,
    refetchInterval: (q) => (q.state.data?.running ? 10_000 : false), // poll while a run is going on
  });
  const items = list.data?.items ?? [];
  const id = picked ?? items[0]?.id ?? null;
  const detail = useQuery({ queryKey: ["intel-report", id], queryFn: () => fetchIntelReport(id as number), enabled: id !== null });
  const run = useMutation({
    mutationFn: runIntelReports,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["intel-reports"] }),
  });

  // When a run finishes, show the newest report.
  const running = list.data?.running ?? false;
  useEffect(() => {
    if (!running) setPicked(null);
  }, [running]);

  const index = items.findIndex((r) => r.id === id);
  const before = index >= 0 ? items[index + 1]?.headline : undefined;
  const d = detail.data;
  const cov = (d?.reports?.coverage?.summary ?? {}) as {
    jobs?: number; with_intel?: number; with_intel_pct?: number; older_rules?: number; tech?: number;
    filled_pct?: Record<string, number | null>; rules_version?: string;
  };
  const gaps = (d?.reports?.gaps?.summary ?? {}) as Record<string, { total: number; empty: number; hint: number; silent: number }>;

  const acc: [string, string, keyof IntelHeadline][] = [
    ["Remote / on-site read right", "Remote, hybrid or on-site: what we read vs what the job site says.", "work_model"],
    ["Contract / full-time read right", "Contract, full-time or part-time: what we read vs what the job site says.", "engagement"],
    ["Tech / non-tech sorted right", "Is the job a tech job (developer, QA, data...) or not (sales, driver, nurse...)?", "is_tech"],
    ["Duplicates found right", "When we say two posts are the same job, how often that is true.", "dedup_precision"],
  ];
  const below = d ? acc.filter(([, , k]) => d.headline[k] !== null && (d.headline[k] as number) < TARGET) : [];
  const devItems = TABLES.reduce((n, t) => n + (d?.reports?.[t.key]?.total ?? 0), 0);

  return (
    <>
      <Header
        title="Job Intelligence report"
        subtitle="Every job post is read automatically to find: remote or on-site, contract or full-time, tech or not, skill area and seniority. This checks how well that works. Checked every Friday at 5:30 pm."
        action={
          <div className="flex flex-col items-end gap-1">
            <button
              type="button"
              onClick={() => run.mutate()}
              disabled={running || run.isPending}
              className="min-h-11 px-4 rounded-lg bg-brand text-white text-sm font-semibold border-0 cursor-pointer hover:bg-brand-dark disabled:opacity-60 disabled:cursor-not-allowed"
            >
              {running ? "Checking… (about 5 min)" : "Check now"}
            </button>
            {run.isError ? <span role="alert" className="text-xs text-danger">{run.error instanceof Error ? run.error.message : "Could not start"}</span> : null}
          </div>
        }
      />

      {list.isLoading ? <Loading /> : null}
      {list.isError ? <ErrorBox error={list.error} /> : null}
      {list.data && items.length === 0 ? (
        <p className="m-0 p-5 rounded-xl bg-white border border-line text-sm text-muted">
          Not checked yet. It runs every Friday at 5:30 pm; press Check now to run it now.
        </p>
      ) : null}

      {items.length > 0 && id !== null ? (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <label htmlFor="week" className="text-sm font-medium text-body">Check from</label>
            <select
              id="week"
              value={id}
              onChange={(e) => setPicked(Number(e.target.value))}
              className="min-h-10 px-3 border border-line-strong rounded-lg text-sm bg-white text-ink"
            >
              {items.map((r) => (
                <option key={r.id} value={r.id}>
                  {formatDateTime(r.at)}{r.trigger === "button" ? " · run by hand" : ""}{r.ok ? "" : " · some parts failed"}
                </option>
              ))}
            </select>
          </div>

          {detail.isLoading ? <Loading /> : null}
          {detail.isError ? <ErrorBox error={detail.error} /> : null}
          {d && Object.keys(d.errors ?? {}).length ? (
            <p role="alert" className="m-0 p-3 rounded-lg bg-warning-soft border border-warning/20 text-warning text-sm">
              Some parts could not be checked this time: {Object.entries(d.errors).map(([k, v]) => `${d.labels?.[k] ?? k} (${v})`).join("; ")}
            </p>
          ) : null}

          {d ? (
            <>
              <section aria-labelledby="short" className="bg-white border border-line rounded-xl p-5 flex flex-col gap-2">
                <SectionTitle id="short">Summary</SectionTitle>
                <ul className="m-0 pl-5 flex flex-col gap-1 text-[15px]">
                  <li>
                    {below.length === 0
                      ? `Job posts are read well: every check is at or above the ${TARGET}% target.`
                      : `${below.length} of ${acc.length} checks are below the ${TARGET}% target: ${below.map(([l]) => l.replace(" read right", "").replace(" sorted right", "").replace(" found right", "")).join(", ")}. The developer lists below show what to fix.`}
                  </li>
                  {cov.jobs !== undefined && cov.with_intel !== undefined ? (
                    <li>{cov.with_intel.toLocaleString()} of {cov.jobs.toLocaleString()} live jobs have been read ({pct(cov.with_intel_pct)}).</li>
                  ) : null}
                  {cov.older_rules ? (
                    <li>{cov.older_rules.toLocaleString()} jobs were read with older rules; they are read again automatically, nothing to do.</li>
                  ) : null}
                  <li>An empty detail (for example no seniority) usually means the job post itself does not say it, not that something is broken.</li>
                </ul>
              </section>

              <section aria-labelledby="acc" className="flex flex-col gap-3">
                <div className="flex flex-col gap-1">
                  <SectionTitle id="acc">Are job posts read correctly?</SectionTitle>
                  <p className="m-0 text-[13px] text-muted">
                    Many job sites fill in these details themselves. We compare what we read from the text with what the site says. Target: {TARGET}% or more.
                  </p>
                </div>
                <div className="grid gap-4 grid-cols-[repeat(auto-fit,minmax(220px,1fr))]">
                  {acc.map(([label, help, k]) => (
                    <AccuracyCard key={k} label={label} help={help} k={k} now={d.headline} before={before} />
                  ))}
                </div>
              </section>

              <section aria-labelledby="cov" className="bg-white border border-line rounded-xl p-5 flex flex-col gap-4">
                <div className="flex flex-col gap-1">
                  <SectionTitle id="cov">How much was read</SectionTitle>
                </div>
                <dl className="m-0 grid gap-4 grid-cols-[repeat(auto-fit,minmax(160px,1fr))]">
                  {[
                    ["Live jobs", cov.jobs?.toLocaleString() ?? "–", ""],
                    ["Read by the system", cov.with_intel !== undefined ? `${cov.with_intel.toLocaleString()} (${pct(cov.with_intel_pct)})` : "–", ""],
                    ["Tech jobs", cov.tech?.toLocaleString() ?? "–", "Jobs we work on"],
                    ["Read with older rules", cov.older_rules?.toLocaleString() ?? "–", "Read again automatically"],
                  ].map(([k, v, h]) => (
                    <div key={k} className="flex flex-col gap-1">
                      <dt className="text-[13px] text-muted">{k}</dt>
                      <dd className="m-0 text-lg font-semibold text-ink">{v}</dd>
                      {h ? <dd className="m-0 text-xs text-muted">{h}</dd> : null}
                    </div>
                  ))}
                </dl>
                <div className="flex flex-col gap-2">
                  <span className="text-[13px] text-muted">How often each detail was found (out of the jobs read)</span>
                  {Object.entries(cov.filled_pct ?? {}).map(([f, v]) => (
                    <div key={f} className="grid grid-cols-[150px_1fr_56px] items-center gap-3 text-sm">
                      <span className="text-body">{FIELD_LABELS[f] ?? f}</span>
                      <span aria-hidden="true" className="h-2 rounded-full bg-line overflow-hidden">
                        <span className="block h-full bg-brand" style={{ width: `${v ?? 0}%` }} />
                      </span>
                      <span className="text-right tabular-nums text-ink">{pct(v)}</span>
                    </div>
                  ))}
                </div>
              </section>

              <section aria-labelledby="gaps" className="bg-white border border-line rounded-xl overflow-hidden">
                <div className="px-5 pt-5 pb-3 flex flex-col gap-1">
                  <SectionTitle id="gaps">Why some details are empty</SectionTitle>
                  <p className="m-0 text-[13px] text-muted">
                    We open a random sample of jobs where a detail is empty and look at the post. Only the middle column can be improved.
                  </p>
                </div>
                <div className="relative overflow-x-auto">
                  <table className="w-full min-w-[560px] border-collapse text-sm">
                    <thead>
                      <tr className="text-left text-muted text-xs uppercase tracking-wide">
                        <th scope="col" className="px-5 py-2.5 font-semibold">Detail</th>
                        <th scope="col" className="px-5 py-2.5 font-semibold text-right">Empty in sample</th>
                        <th scope="col" className="px-5 py-2.5 font-semibold text-right">Post mentions it — we missed it (can fix)</th>
                        <th scope="col" className="px-5 py-2.5 font-semibold text-right">Post doesn't say — nothing to do</th>
                      </tr>
                    </thead>
                    <tbody>
                      {["role_family", "work_model", "engagement", "seniority"].filter((f) => gaps[f]).map((f) => (
                        <tr key={f} className="border-t border-line-soft">
                          <td className="px-5 py-2.5 text-body">{FIELD_LABELS[f]}</td>
                          <td className="px-5 py-2.5 text-right tabular-nums">{gaps[f].empty} of {gaps[f].total}</td>
                          <td className="px-5 py-2.5 text-right tabular-nums">{gaps[f].hint}</td>
                          <td className="px-5 py-2.5 text-right tabular-nums">{gaps[f].silent}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>

              <details className="group bg-white border border-line rounded-xl">
                <summary className="min-h-11 px-5 py-3 cursor-pointer text-sm font-semibold text-ink flex flex-wrap items-center gap-2">
                  For developers: lists to improve the rules
                  <span className="font-normal text-muted">({devItems.toLocaleString()} items · rules {d.rules_version} · took {Math.round(d.seconds)} s) — admins can skip this</span>
                </summary>
                <div className="flex flex-col gap-4 p-4 pt-0">
                  {TABLES.map((t) => (
                    <DataTable key={`${id}-${t.key}`} part={d.reports?.[t.key]} table={t} reportId={d.id} />
                  ))}
                </div>
              </details>
            </>
          ) : null}
        </>
      ) : null}
    </>
  );
}
