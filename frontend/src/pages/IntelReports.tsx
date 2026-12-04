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

/** Agent 2 weekly reports (admins only): accuracy, coverage, new skills, pay text without a rate, titles, gaps. */

const TARGET = 95;
const SHOWN = 15; // rows per table on the page; the CSV has every saved row

type Column = { key: string; label: string; align?: "right" };

const TABLES: { key: string; title: string; hint: string; columns: Column[] }[] = [
  {
    key: "unknown_skills",
    title: "New skill candidates",
    hint: "Frequent in tech job posts, rare elsewhere, not in the ontology yet. Real skills go into ontology.py.",
    columns: [{ key: "term", label: "Term" }, { key: "companies", label: "Companies", align: "right" },
      { key: "tech_docs", label: "Tech posts", align: "right" }, { key: "other_docs", label: "Other posts", align: "right" }],
  },
  {
    key: "unparsed_money",
    title: "Pay text without a rate",
    hint: "Money-like text in posts where no rate was read, grouped by format (digits shown as 9).",
    columns: [{ key: "shape", label: "Format" }, { key: "jobs", label: "Jobs", align: "right" }, { key: "example", label: "Example" }],
  },
  {
    key: "unknown_titles",
    title: "Titles without a role family",
    hint: "Most common titles the rules could not place in a role family.",
    columns: [{ key: "title", label: "Title" }, { key: "n", label: "Jobs", align: "right" },
      { key: "example_company", label: "Example company" }],
  },
  {
    key: "accuracy",
    title: "Wrong cases from the accuracy check",
    hint: "The rules' answer vs the source's own field, with the job it came from.",
    columns: [{ key: "check", label: "Check" }, { key: "field", label: "Field" }, { key: "title", label: "Job title" },
      { key: "truth", label: "Source says" }, { key: "predicted", label: "Rules said" }],
  },
];

const FIELD_LABELS: Record<string, string> = {
  role_family: "Role family", is_tech: "Tech / not tech", seniority: "Seniority", work_model: "Work model", engagement: "Engagement",
};

function pct(v: number | null | undefined): string {
  return v === null || v === undefined ? "–" : `${v}%`;
}

function Delta({ now, before }: { now: number | null | undefined; before: number | null | undefined }) {
  if (now === null || now === undefined || before === null || before === undefined) return null;
  const d = Math.round((now - before) * 10) / 10;
  if (d === 0) return <span className="text-xs text-muted">same as last week</span>;
  const up = d > 0;
  return (
    <span className={`text-xs font-semibold ${up ? "text-[#067647]" : "text-[#B42318]"}`}>
      {up ? "▲" : "▼"} {Math.abs(d)} pts <span className="sr-only">{up ? "up" : "down"} since last week</span>
    </span>
  );
}

function AccuracyCard({ label, k, now, before }: { label: string; k: keyof IntelHeadline; now: IntelHeadline; before?: IntelHeadline }) {
  const v = now[k];
  const below = v !== null && v < TARGET;
  return (
    <div className="bg-white border border-line rounded-xl p-5 flex flex-col gap-2">
      <span className="text-[13px] text-muted font-medium">{label}</span>
      <span className="font-display text-[32px] font-semibold leading-none">{pct(v)}</span>
      <span className="flex flex-wrap items-center gap-2">
        <Delta now={v} before={before?.[k]} />
        <span className={`text-xs ${below ? "text-[#B54708]" : "text-muted"}`}>target {TARGET}%</span>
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
      <div className="overflow-x-auto">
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
                <td colSpan={table.columns.length} className="px-5 py-6 text-center text-muted">Nothing found this week.</td>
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

  return (
    <>
      <Header
        title="Job Intelligence reports"
        subtitle="Job Intelligence checks, every Friday at 5:30 pm."
        action={
          <div className="flex flex-col items-end gap-1">
            <button
              type="button"
              onClick={() => run.mutate()}
              disabled={running || run.isPending}
              className="min-h-11 px-4 rounded-lg bg-brand text-white text-sm font-semibold border-0 cursor-pointer hover:bg-brand-dark disabled:opacity-60 disabled:cursor-not-allowed"
            >
              {running ? "Running… (about 5 min)" : "Run now"}
            </button>
            {run.isError ? <span role="alert" className="text-xs text-[#B42318]">{run.error instanceof Error ? run.error.message : "Could not start"}</span> : null}
          </div>
        }
      />

      {list.isLoading ? <Loading /> : null}
      {list.isError ? <ErrorBox error={list.error} /> : null}
      {list.data && items.length === 0 ? (
        <p className="m-0 p-5 rounded-xl bg-white border border-line text-sm text-muted">
          No reports yet. They run every Sunday night; press Run now to make the first one.
        </p>
      ) : null}

      {items.length > 0 && id !== null ? (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <label htmlFor="week" className="text-sm font-medium text-body">Report</label>
            <select
              id="week"
              value={id}
              onChange={(e) => setPicked(Number(e.target.value))}
              className="min-h-10 px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white text-ink"
            >
              {items.map((r) => (
                <option key={r.id} value={r.id}>
                  {formatDateTime(r.at)} · {r.week}{r.trigger === "button" ? " · run by hand" : ""}{r.ok ? "" : " · some failed"}
                </option>
              ))}
            </select>
            {d ? <span className="text-[13px] text-muted">Rules {d.rules_version} · took {Math.round(d.seconds)} s</span> : null}
          </div>

          {detail.isLoading ? <Loading /> : null}
          {detail.isError ? <ErrorBox error={detail.error} /> : null}
          {d && Object.keys(d.errors ?? {}).length ? (
            <p role="alert" className="m-0 p-3 rounded-lg bg-[#FFFAEB] border border-[#FEDF89] text-[#B54708] text-sm">
              Some reports failed this time: {Object.entries(d.errors).map(([k, v]) => `${d.labels?.[k] ?? k} (${v})`).join("; ")}
            </p>
          ) : null}

          {d ? (
            <>
              <section aria-labelledby="acc" className="flex flex-col gap-3">
                <SectionTitle id="acc">Accuracy against the sources' own fields</SectionTitle>
                <div className="grid gap-4 grid-cols-[repeat(auto-fit,minmax(200px,1fr))]">
                  <AccuracyCard label="Work model" k="work_model" now={d.headline} before={before} />
                  <AccuracyCard label="Engagement" k="engagement" now={d.headline} before={before} />
                  <AccuracyCard label="Tech / not tech" k="is_tech" now={d.headline} before={before} />
                  <AccuracyCard label="Dedup precision" k="dedup_precision" now={d.headline} before={before} />
                </div>
              </section>

              <section aria-labelledby="cov" className="bg-white border border-line rounded-xl p-5 flex flex-col gap-4">
                <SectionTitle id="cov">Coverage</SectionTitle>
                <dl className="m-0 grid gap-4 grid-cols-[repeat(auto-fit,minmax(160px,1fr))]">
                  {[
                    ["Jobs", cov.jobs?.toLocaleString() ?? "–"],
                    ["With intel", cov.with_intel !== undefined ? `${cov.with_intel.toLocaleString()} (${pct(cov.with_intel_pct)})` : "–"],
                    ["Tech jobs", cov.tech?.toLocaleString() ?? "–"],
                    ["On older rules", cov.older_rules?.toLocaleString() ?? "–"],
                  ].map(([k, v]) => (
                    <div key={k} className="flex flex-col gap-1">
                      <dt className="text-[13px] text-muted">{k}</dt>
                      <dd className="m-0 text-lg font-semibold text-ink">{v}</dd>
                    </div>
                  ))}
                </dl>
                <div className="flex flex-col gap-2">
                  <span className="text-[13px] text-muted">Field filled in (share of jobs with intel)</span>
                  {Object.entries(cov.filled_pct ?? {}).map(([f, v]) => (
                    <div key={f} className="grid grid-cols-[140px_1fr_56px] items-center gap-3 text-sm">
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
                  <SectionTitle id="gaps">Why fields are empty</SectionTitle>
                  <p className="m-0 text-[13px] text-muted">
                    On a random sample. "Hint in the post" = the post has a word for it but the rules missed it (worth fixing);
                    "Post is silent" = nothing to read.
                  </p>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[520px] border-collapse text-sm">
                    <thead>
                      <tr className="text-left text-muted text-xs uppercase tracking-wide">
                        <th scope="col" className="px-5 py-2.5 font-semibold">Field</th>
                        <th scope="col" className="px-5 py-2.5 font-semibold text-right">Empty</th>
                        <th scope="col" className="px-5 py-2.5 font-semibold text-right">Hint in the post</th>
                        <th scope="col" className="px-5 py-2.5 font-semibold text-right">Post is silent</th>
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

              {TABLES.map((t) => (
                <DataTable key={`${id}-${t.key}`} part={d.reports?.[t.key]} table={t} reportId={d.id} />
              ))}
            </>
          ) : null}
        </>
      ) : null}
    </>
  );
}
