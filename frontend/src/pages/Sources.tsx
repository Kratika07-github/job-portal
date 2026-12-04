import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { addAtsBoard, fetchAtsBoards, fetchAtsSummary, fetchSourceHealth, fetchStats, updateSource, type AtsBoard, type Source } from "../api";
import {
  Badge, Banner, Button, Card, CardHeader, ErrorState, inputCls, labelCls, LoadingRows, MiniStat, PageHeader, Pagination, Segmented, selectCls, StatCard, tdCls, thCls,
} from "../components/kit";
import { RankList } from "../components/kit/charts";
import PagedRankList from "../components/kit/PagedRankList";
import { sourceName, SourceBadge, StatusPill, SOURCE_NAMES } from "../components/ui";
import StopFetch from "../components/StopFetch";
import { useSync } from "../hooks/useSync";
import { formatDateTime, timeAgo } from "../lib/format";

type Tab = "sources" | "quality" | "boards";

const FIELD_LABELS: Record<string, string> = {
  company: "Company", location: "Location", countries: "Countries", employment: "Employment", salary: "Salary",
  tags: "Tags", description: "Description", apply_url: "Apply URL", posted: "Posted",
};
const cellCls = (v: number) => (v >= 90 ? "bg-success-soft text-success" : v >= 50 ? "bg-line-soft text-body" : "bg-orange-soft text-orange");
const BOARD_PROVIDERS: AtsBoard["provider"][] = ["greenhouse", "lever", "ashby", "workday", "smartrecruiters", "workable_board", "recruitee", "personio", "teamtailor", "breezy", "bamboohr", "rippling"];

function SourceRow({ src }: { src: Source }) {
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: (body: { priority?: Source["priority"]; access_status?: Source["access_status"] }) => updateSource(src.name, body),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["sources"] }); qc.invalidateQueries({ queryKey: ["source-health"] }); },
  });
  return (
    <tr className="align-top hover:bg-hover">
      <td className={tdCls}>
        <div className="font-bold flex items-center gap-2 flex-wrap">{src.display_name}{src.access_status !== "approved" ? <Badge tone={src.access_status === "blocked" ? "danger" : "warning"}>{src.access_status}</Badge> : null}</div>
        <div className="text-xs text-muted break-all max-w-[260px]">{src.base_url}</div>
      </td>
      <td className={`${tdCls} text-body`}>{src.access_method}</td>
      <td className={tdCls}>
        <div className="text-body">{timeAgo(src.last_sync_at)}</div>
        <div className="text-xs text-muted">{src.schedule_hours ? `every ${src.schedule_hours}h · next ${formatDateTime(src.next_run_at)}` : "by hand"}</div>
      </td>
      <td className={`${tdCls} tnum`}>{src.last_new_jobs ?? "—"} <span className="text-muted">/ {src.last_job_count ?? "—"}</span></td>
      <td className={`${tdCls} tnum`}>{src.failure_count}</td>
      <td className={tdCls}>
        <StatusPill status={src.status} />
        {src.last_error ? <div className="mt-1.5 text-xs text-danger max-w-[240px] break-words">{src.last_error}</div> : null}
      </td>
      <td className={tdCls}>
        <div className="flex flex-col gap-1.5 min-w-[140px]">
          <label className="sr-only" htmlFor={`prio-${src.name}`}>Priority of {src.display_name}</label>
          <select id={`prio-${src.name}`} value={src.priority} disabled={m.isPending} onChange={(e) => m.mutate({ priority: e.target.value as Source["priority"] })} className={`${selectCls} min-h-9 text-[13px]`}>
            <option value="high">High priority</option><option value="normal">Normal priority</option><option value="low">Low priority</option>
          </select>
          <label className="sr-only" htmlFor={`acc-${src.name}`}>Access of {src.display_name}</label>
          <select id={`acc-${src.name}`} value={src.access_status} disabled={m.isPending}
            onChange={(e) => {
              const v = e.target.value as Source["access_status"];
              if (v !== "approved" && !window.confirm(`${v === "paused" ? "Pause" : "Block"} ${src.display_name}? It will not be fetched until approved again.`)) return;
              m.mutate({ access_status: v });
            }} className={`${selectCls} min-h-9 text-[13px]`}>
            <option value="approved">Approved</option><option value="paused">Paused</option><option value="blocked">Blocked</option>
          </select>
          {m.isError ? <span role="alert" className="text-xs text-danger">{(m.error as Error).message}</span> : null}
        </div>
      </td>
    </tr>
  );
}

function AddBoard() {
  const qc = useQueryClient();
  const [provider, setProvider] = useState<string>("greenhouse");
  const [slug, setSlug] = useState("");
  const [company, setCompany] = useState("");
  const m = useMutation({
    mutationFn: () => addAtsBoard(provider, slug.trim(), company.trim()),
    onSuccess: () => { setSlug(""); setCompany(""); qc.invalidateQueries({ queryKey: ["ats-boards"] }); qc.invalidateQueries({ queryKey: ["ats-summary"] }); },
  });
  const submit = (e: FormEvent) => { e.preventDefault(); if (slug.trim()) m.mutate(); };
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-3 p-4 rounded-2xl bg-canvas border border-line">
      <div className="flex flex-col gap-1.5 flex-[1_1_160px]">
        <label htmlFor="b-prov" className={labelCls}>ATS</label>
        <select id="b-prov" value={provider} onChange={(e) => setProvider(e.target.value)} className={selectCls}>
          {BOARD_PROVIDERS.map((p) => <option key={p} value={p}>{sourceName(p)}</option>)}
        </select>
      </div>
      <div className="flex flex-col gap-1.5 flex-[1_1_180px]">
        <label htmlFor="b-slug" className={labelCls}>Board slug</label>
        <input id="b-slug" value={slug} onChange={(e) => setSlug(e.target.value)} placeholder="e.g. stripe" required className={inputCls} />
      </div>
      <div className="flex flex-col gap-1.5 flex-[2_1_220px]">
        <label htmlFor="b-co" className={labelCls}>Company name (optional)</label>
        <input id="b-co" value={company} onChange={(e) => setCompany(e.target.value)} placeholder="e.g. Stripe" className={inputCls} />
      </div>
      <Button type="submit" variant="primary" icon="plus" disabled={m.isPending || !slug.trim()}>{m.isPending ? "Checking…" : "Add board"}</Button>
      <p className="m-0 basis-full text-xs text-muted">The board is checked first and switched on only if it lists open jobs.</p>
      {m.isError ? <div className="basis-full"><ErrorState error={m.error} compact /></div> : null}
      {m.data ? <div className="basis-full"><Banner tone="success" icon="check">Added {m.data.provider}/{m.data.slug} · {m.data.open_jobs ?? 0} open jobs · {m.data.enabled ? "fetching on" : "not switched on"}</Banner></div> : null}
    </form>
  );
}

export default function Sources() {
  const [tab, setTab] = useState<Tab>("sources");
  const [boardPage, setBoardPage] = useState(1);
  const { sources, running, start, startError, stopping, stop, stopError } = useSync();
  const health = useQuery({ queryKey: ["source-health"], queryFn: fetchSourceHealth, refetchInterval: 60_000 });
  const stats = useQuery({ queryKey: ["stats"], queryFn: fetchStats });
  const atsSummary = useQuery({ queryKey: ["ats-summary"], queryFn: fetchAtsSummary });
  const atsBoards = useQuery({ queryKey: ["ats-boards"], queryFn: fetchAtsBoards, enabled: tab === "boards" });
  const list = sources.data?.sources ?? [];
  const ok = list.filter((s) => s.status === "ok").length;
  const s = atsSummary.data;
  const fieldKeys = Object.keys(FIELD_LABELS);

  return (
    <>
      <PageHeader
        eyebrow="Admin"
        title="Sources"
        subtitle={sources.data ? (sources.data.scheduler_on ? "Automatic fetching is on" : "Automatic fetching is off: use Fetch latest jobs") : "Job sources, data quality and company ATS boards"}
        actions={<>{running ? <span role="status" className="inline-flex items-center gap-1.5 h-8 px-3 rounded-full bg-danger-soft text-danger text-xs font-semibold whitespace-nowrap"><span aria-hidden="true" className="w-1.5 h-1.5 rounded-full bg-danger animate-pulse" />{stopping ? "Stopping after the current source" : "Fetching all sources, page refreshes"}</span> : null}<Button variant="primary" icon="refresh" onClick={start} disabled={running} className={running ? "[&>svg]:animate-spin" : ""}>{running ? "Fetching…" : "Fetch latest jobs"}</Button><StopFetch running={running} stopping={stopping} onStop={stop} /></>}
      />
      {startError ? <ErrorState error={startError} compact /> : null}
      {stopError ? <ErrorState error={stopError} compact /> : null}

      <section aria-label="Source numbers" className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard tone="dark" icon="database" label="Sources OK" loading={sources.isLoading} value={list.length ? `${ok} / ${list.length}` : "—"} hint={sources.data ? `${list.filter((x) => x.access_status !== "approved").length} paused or blocked` : undefined} />
        <StatCard icon="alert" label="Problems" loading={health.isLoading} value={health.data ? health.data.counts.critical + health.data.counts.warning : "—"} hint={health.data ? `${health.data.counts.critical} critical · ${health.data.counts.warning} warnings` : undefined} />
        <StatCard icon="briefcase" label="Jobs (each once)" loading={stats.isLoading} value={stats.data?.total_jobs.toLocaleString() ?? "—"} hint={stats.data ? `last sync ${timeAgo(stats.data.last_sync_at).toLowerCase()}` : undefined} />
        <StatCard icon="layers" label="Live ATS open jobs" loading={atsSummary.isLoading} value={s?.live_open_jobs.toLocaleString() ?? "—"} hint={s ? `${(s.boards_by_status.verified ?? 0).toLocaleString()} verified boards` : undefined} />
      </section>

      <Segmented<Tab> label="Sources section" value={tab} onChange={setTab} options={[{ value: "sources", label: "Sources & health" }, { value: "quality", label: "Data quality" }, { value: "boards", label: "ATS boards" }]} />

      {tab === "sources" ? (
        <>
          {health.isError ? <ErrorState error={health.error} compact /> : null}
          {health.data && health.data.problems.length === 0 ? <Banner tone="success" icon="check">All sources are healthy.</Banner> : null}
          {health.data && health.data.problems.length ? (
            <Card className="flex flex-col gap-3">
              <CardHeader title="Needs attention" subtitle="Checked every minute, worst first" />
              <ul className="m-0 p-0 list-none flex flex-col gap-2">
                {health.data.problems.map((p) => (
                  <li key={`${p.source}-${p.kind}`} className="flex items-start gap-3 p-3 rounded-xl border border-line">
                    <Badge tone={p.level === "critical" ? "danger" : p.level === "warning" ? "warning" : "info"} dot>{p.level}</Badge>
                    <span className="flex-1 min-w-0 text-sm"><strong>{p.display_name}</strong> · {p.message}</span>
                    {p.since ? <span className="text-xs text-muted whitespace-nowrap">last OK {formatDateTime(p.since)}</span> : null}
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}
          {sources.isError ? <ErrorState error={sources.error} onRetry={() => sources.refetch()} /> : null}
          {sources.isLoading ? <Card><LoadingRows rows={8} /></Card> : null}
          {list.length ? (
            <Card padded={false} className="overflow-hidden">
              <div className="cu-scroll relative overflow-auto max-h-[440px]">
                <table className="w-full min-w-[1040px] border-collapse text-sm">
                  <thead className="sticky top-0 z-[1]"><tr>
                    <th scope="col" className={thCls}>Source</th><th scope="col" className={thCls}>Method</th><th scope="col" className={thCls}>Last sync</th>
                    <th scope="col" className={thCls}>New / seen</th><th scope="col" className={thCls}>Failures</th><th scope="col" className={thCls}>Status</th><th scope="col" className={thCls}>Controls</th>
                  </tr></thead>
                  <tbody>{list.map((src) => <SourceRow key={src.name} src={src} />)}</tbody>
                </table>
              </div>
            </Card>
          ) : null}
        </>
      ) : null}

      {tab === "quality" ? (
        <>
          {stats.isError ? <ErrorState error={stats.error} onRetry={() => stats.refetch()} /> : null}
          {stats.isLoading ? <Card><LoadingRows rows={8} /></Card> : null}
          {stats.data ? (
            <div className="grid grid-cols-1 xl:grid-cols-3 gap-4 items-stretch">
              <Card className="flex flex-col gap-4 xl:h-[470px]">
                <CardHeader title="Jobs by source" subtitle={`Each job counted once \u00B7 ${stats.data.cross_source_duplicates.toLocaleString()} copies on other sites hidden`} />
                <div className="cu-scroll max-h-[276px] xl:max-h-none flex-1 min-h-0 overflow-y-auto pr-2"><RankList items={[...stats.data.by_source].sort((a, b) => b.count - a.count).map((b) => ({ key: b.source, label: b.display_name, value: b.count }))} /></div>
              </Card>
              <Card padded={false} className="xl:col-span-2 overflow-hidden flex flex-col xl:h-[470px]">
                <div className="p-5 sm:p-6 pb-3"><CardHeader title="Field completeness by source" subtitle="Share of jobs where each field is filled · orange = under 50%" /></div>
                <div className="cu-scroll relative overflow-auto max-h-[352px] xl:max-h-none flex-1 min-h-0">
                  <table className="w-full min-w-[820px] border-collapse text-sm">
                    <thead className="sticky top-0 z-[1]"><tr>
                      <th scope="col" className={thCls}>Source</th>
                      {fieldKeys.map((k) => <th key={k} scope="col" className={`${thCls} text-center`}>{FIELD_LABELS[k]}</th>)}
                    </tr></thead>
                    <tbody>
                      {stats.data.completeness.map((row) => (
                        <tr key={row.source}>
                          <th scope="row" className={`${tdCls} text-left font-semibold`}>{row.display_name}</th>
                          {fieldKeys.map((k) => {
                            const v = row.fields[k] ?? 0;
                            return <td key={k} className={`${tdCls} text-center`}><span className={`inline-block min-w-[50px] px-2 py-1 rounded-md text-xs font-bold tnum ${cellCls(v)}`}>{v}%</span></td>;
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            </div>
          ) : null}
        </>
      ) : null}

      {tab === "boards" ? (
        <>
          {atsSummary.isError ? <ErrorState error={atsSummary.error} compact /> : null}
          {s ? (
            <Card className="flex flex-col gap-5">
              <CardHeader title="Company ATS boards" subtitle="From the seed lists and from checking target company names. Only live, verified boards are fetched." />
              <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                <MiniStat label="Companies checked" value={s.companies_checked.toLocaleString()} hint={`${s.companies_left.toLocaleString()} left to check`} />
                <MiniStat label="Boards found" value={s.companies_found.toLocaleString()} hint={`${s.hit_rate}% name-check hit rate`} />
                <MiniStat label="Seed boards checked" value={s.seed_boards_checked.toLocaleString()} />
                <MiniStat label="Live open jobs" value={s.live_open_jobs.toLocaleString()} />
              </div>
              <div>
                <h3 className="m-0 mb-3 text-xs font-bold uppercase tracking-wide text-muted">Live boards by ATS</h3>
                <PagedRankList per={7} items={Object.entries(s.live_by_provider).sort((a, b) => b[1] - a[1]).map(([k, v]) => ({ key: k, label: SOURCE_NAMES[k] ?? k, value: v }))} empty="No live boards yet." />
              </div>
              <AddBoard />
            </Card>
          ) : atsSummary.isLoading ? <Card><LoadingRows rows={6} /></Card> : null}
          <Card padded={false} className="overflow-hidden">
            <div className="p-5 sm:p-6 pb-3"><CardHeader title="Top live boards" subtitle="By open jobs (top 100)" /></div>
            {atsBoards.isLoading ? <div className="px-6 pb-6"><LoadingRows rows={6} /></div> : null}
            {atsBoards.isError ? <div className="px-6 pb-6"><ErrorState error={atsBoards.error} compact onRetry={() => atsBoards.refetch()} /></div> : null}
            {atsBoards.data && atsBoards.data.length === 0 ? <p className="m-0 px-6 pb-6 text-sm text-muted">No boards found yet.</p> : null}
            {atsBoards.data && atsBoards.data.length ? (
              <div className="relative">
                <table className="w-full table-auto border-collapse text-sm">
                  <thead><tr>
                    <th scope="col" className={thCls}>Company</th><th scope="col" className={thCls}>ATS</th><th scope="col" className={thCls}>Board</th>
                    <th scope="col" className={`${thCls} text-right`}>Open jobs</th><th scope="col" className={thCls}>Status</th><th scope="col" className={thCls}>Last fetched</th>
                  </tr></thead>
                  <tbody>
                    {atsBoards.data.slice((boardPage - 1) * 7, boardPage * 7).map((b) => (
                      <tr key={b.id} className="align-top hover:bg-hover">
                        <td className={`${tdCls} font-semibold`}>{b.company_name}</td>
                        <td className={tdCls}><SourceBadge source={b.provider} /></td>
                        <td className={`${tdCls} text-body`}>{b.slug}</td>
                        <td className={`${tdCls} text-right tnum`}>{b.open_jobs ?? "—"}</td>
                        <td className={tdCls}>
                          <Badge tone={b.status === "verified" ? "success" : "orange"}>{b.status === "verified" ? "Verified" : "Unverified"}</Badge>
                          {b.verify_reason ? <div className="mt-1 text-xs text-muted max-w-[280px]">{b.verify_reason}</div> : null}
                        </td>
                        <td className={`${tdCls} text-muted`}>{formatDateTime(b.last_synced_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              <div className="px-5 py-4 border-t border-line-soft"><Pagination page={boardPage} pages={Math.ceil(atsBoards.data.length / 7)} onPage={setBoardPage} summary={`${atsBoards.data.length} boards`} /></div>
              </div>
            ) : null}
          </Card>
        </>
      ) : null}
    </>
  );
}
