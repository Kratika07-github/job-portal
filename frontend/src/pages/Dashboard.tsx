import { useQuery } from "@tanstack/react-query";

import { fetchStats, type NameCount } from "../api";
import FetchButton from "../components/FetchButton";
import { Card, ErrorBox, Loading, PageHeader, SectionTitle, StatusPill } from "../components/ui";
import { useSync } from "../hooks/useSync";
import { formatDateTime } from "../lib/format";

const FIELD_LABELS: Record<string, string> = {
  company: "Company",
  location: "Location",
  countries: "Countries",
  employment: "Employment",
  salary: "Salary",
  tags: "Tags",
  description: "Description",
  apply_url: "Apply URL",
  posted: "Posted",
};

function cellClass(v: number): string {
  if (v >= 90) return "bg-brand-soft text-brand-dark";
  if (v >= 50) return "bg-[#F2F4F7] text-body";
  return "bg-[#FEF3E7] text-[#9A3412]";
}

function StatCard({ label, value, hint }: { label: string; value: string | number; hint: string }) {
  return (
    <div className="bg-white border border-line rounded-xl p-5 flex flex-col gap-2">
      <span className="text-[13px] text-muted font-medium">{label}</span>
      <span className="font-display text-[32px] font-semibold leading-none">{value}</span>
      <span className="text-xs text-muted">{hint}</span>
    </div>
  );
}

function RankedBars({ items, emptyText }: { items: NameCount[]; emptyText: string }) {
  if (items.length === 0) return <p className="m-0 text-sm text-muted">{emptyText}</p>;
  const max = Math.max(...items.map((i) => i.count));
  return (
    <ol className="m-0 p-0 list-none flex flex-col gap-3">
      {items.map((i) => (
        <li key={i.name} className="flex flex-col gap-1">
          <div className="flex justify-between gap-3 text-sm">
            <span className="font-medium truncate" title={i.name}>{i.name}</span>
            <span className="text-muted shrink-0">{i.count}</span>
          </div>
          <div className="h-2 rounded-full bg-line-soft overflow-hidden">
            <div className="h-full rounded-full bg-brand" style={{ width: `${Math.round((i.count / max) * 100)}%` }} />
          </div>
        </li>
      ))}
    </ol>
  );
}

export default function Dashboard() {
  const stats = useQuery({ queryKey: ["stats"], queryFn: fetchStats });
  const { sources, running, start, startError } = useSync();

  const s = stats.data;
  const maxBySource = Math.max(1, ...(s?.by_source.map((b) => b.count) ?? [1]));
  const fieldKeys = Object.keys(FIELD_LABELS);

  return (
    <>
      <PageHeader
        title="Dashboard"
        subtitle={s ? `Last sync: ${formatDateTime(s.last_sync_at)}` : "Overview of collected jobs"}
        action={<FetchButton running={running} onClick={start} />}
      />

      {running ? (
        <div role="status" className="px-4 py-3 rounded-lg bg-brand-soft border border-[#C7D7FE] text-brand-dark text-sm">
          Fetching jobs from all sources. This takes 1–3 minutes; numbers refresh when it finishes.
        </div>
      ) : null}
      {startError ? <ErrorBox error={startError} /> : null}
      {stats.isError ? <ErrorBox error={stats.error} /> : null}
      {stats.isLoading ? <Loading /> : null}

      {s && s.total_jobs === 0 ? (
        <Card>
          <p className="m-0 text-sm text-muted">No jobs yet. Click “Fetch latest jobs” to load the first batch.</p>
        </Card>
      ) : null}

      {s && s.total_jobs > 0 ? (
        <>
          <section aria-label="Key numbers" className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-4">
            <StatCard label="Total jobs" value={s.total_jobs} hint="unique per source" />
            <StatCard label="Unique companies" value={s.unique_companies} hint="input for ATS discovery" />
            <StatCard label="Active sources" value={s.active_sources} hint="enabled in the registry" />
            <StatCard label="Cross-source duplicates" value={s.cross_source_duplicates} hint="same company + title" />
          </section>

          <div className="flex flex-wrap gap-4">
            <Card className="flex-[1_1_380px] min-w-0 flex flex-col gap-5">
              <SectionTitle>Jobs by source</SectionTitle>
              <div className="flex flex-col gap-4">
                {s.by_source.map((b) => (
                  <div key={b.source} className="flex flex-col gap-1.5">
                    <div className="flex justify-between text-sm">
                      <span className="font-medium">{b.display_name}</span>
                      <span className="text-muted">{b.count} jobs</span>
                    </div>
                    <div className="h-2.5 rounded-full bg-line-soft overflow-hidden">
                      <div className="h-full rounded-full bg-brand" style={{ width: `${Math.round((b.count / maxBySource) * 100)}%` }} />
                    </div>
                  </div>
                ))}
              </div>
            </Card>

            <Card className="flex-[1_1_380px] min-w-0 flex flex-col gap-4">
              <SectionTitle>Source sync status</SectionTitle>
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-sm">
                  <thead>
                    <tr className="text-left text-muted text-xs uppercase tracking-wide">
                      <th scope="col" className="py-2 pr-2 font-semibold">Source</th>
                      <th scope="col" className="p-2 font-semibold">Last sync</th>
                      <th scope="col" className="p-2 font-semibold">New jobs</th>
                      <th scope="col" className="py-2 pl-2 font-semibold">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sources.data?.sources.map((src) => (
                      <tr key={src.name} className="border-t border-line-soft">
                        <td className="py-3 pr-2 font-medium">{src.display_name}</td>
                        <td className="p-2 text-muted">{formatDateTime(src.last_sync_at)}</td>
                        <td className="p-2" title={`Last run: ${src.last_new_jobs ?? 0} new of ${src.last_job_count ?? 0} seen`}>
                          {src.last_new_jobs ?? "—"}
                        </td>
                        <td className="py-3 pl-2"><StatusPill status={src.status} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>

          <Card className="flex flex-col gap-4">
            <div className="flex flex-col gap-1">
              <SectionTitle>Field completeness by source</SectionTitle>
              <p className="m-0 text-sm text-muted">Share of jobs where each field is filled. Orange = under 50%.</p>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] border-collapse text-sm">
                <thead>
                  <tr className="text-muted text-xs uppercase tracking-wide">
                    <th scope="col" className="py-2 pr-2 text-left font-semibold">Source</th>
                    {fieldKeys.map((k) => (
                      <th key={k} scope="col" className="p-2 text-center font-semibold">{FIELD_LABELS[k]}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {s.completeness.map((row) => (
                    <tr key={row.source} className="border-t border-line-soft">
                      <th scope="row" className="py-2.5 pr-2 text-left font-medium">{row.display_name}</th>
                      {fieldKeys.map((k) => {
                        const v = row.fields[k] ?? 0;
                        return (
                          <td key={k} className="px-1 py-1.5 text-center">
                            <span className={`inline-block min-w-[52px] px-2 py-1 rounded-md font-medium ${cellClass(v)}`}>{v}%</span>
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <div className="flex flex-wrap gap-4">
            <Card className="flex-[1_1_380px] min-w-0 flex flex-col gap-4">
              <SectionTitle>Top locations</SectionTitle>
              <RankedBars items={s.top_locations} emptyText="No location data yet." />
            </Card>
            <Card className="flex-[1_1_380px] min-w-0 flex flex-col gap-4">
              <SectionTitle>Top hiring companies</SectionTitle>
              <RankedBars items={s.top_companies} emptyText="No company data yet." />
            </Card>
          </div>
        </>
      ) : null}
    </>
  );
}
