import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { fetchIntelFacets, fetchOutlookForecast, fetchOutlookTrends, fetchTimeToFill, type OutlookFamily, type OutlookForecast } from "../api";
import { Badge, Banner, Card, CardHeader, ErrorState, LoadingRows, PageHeader, Segmented, tdCls, thCls } from "../components/kit";
import { RangeRows, RankList, Sparkline } from "../components/kit/charts";
import { formatDate, label, ROLE_FAMILY_LABELS } from "../lib/format";
import { EligibilityMixCard, WeeklyOpeningsCard } from "./dashboard/widgets";

type Sort = "change" | "volume" | "name";

function lastCounted(f: OutlookFamily) {
  return [...f.weeks].reverse().find((w) => w.ok);
}

function ForecastNote({ fc }: { fc: OutlookForecast | undefined }) {
  if (!fc) return null;
  if (fc.status === "live") {
    const bt = fc.backtest;
    return (
      <p className="m-0 text-xs text-muted">
        Made {fc.week ? formatDate(fc.week) : "this week"} for the next {fc.horizon_weeks ?? 4} weeks. About 8 in 10 real totals fall inside the range.
        {bt && bt.mae_forecast != null ? ` On past data it was off by ${bt.mae_forecast} openings on average (the simple guess "next 4 = last 4" was off by ${bt.mae_plain}); ${bt.inside_pct}% landed inside the range.` : ""}
      </p>
    );
  }
  return (
    <Banner tone="info" icon="clock">
      {fc.status === "held_back" ? "Forecast held back" : "Forecast: collecting data"}
      {fc.note ? ` · ${fc.note}` : ""}. It switches on by itself once there is enough history ({fc.ready_weeks} of {fc.needed_weeks} weeks) and it beats the simple guess.
    </Banner>
  );
}

/** Market Intelligence (route /outlook): demand trends, momentum, forecast, eligibility and time to fill. Read-only. */
export default function Outlook() {
  const trends = useQuery({ queryKey: ["outlook-trends", 12], queryFn: () => fetchOutlookTrends(12), staleTime: 10 * 60_000 });
  const ttf = useQuery({ queryKey: ["outlook-ttf"], queryFn: fetchTimeToFill, staleTime: 10 * 60_000 });
  const fc = useQuery({ queryKey: ["outlook-forecast"], queryFn: fetchOutlookForecast, staleTime: 10 * 60_000 });
  const facets = useQuery({ queryKey: ["intel-facets"], queryFn: fetchIntelFacets, staleTime: 10 * 60_000, retry: false });
  const [sort, setSort] = useState<Sort>("change");
  const t = trends.data;
  const forecastLive = fc.data?.status === "live";

  const rows = useMemo(() => {
    const list = [...(t?.families ?? [])];
    const vol = (f: OutlookFamily) => lastCounted(f)?.raw_new_openings ?? 0;
    if (sort === "change") list.sort((a, b) => (b.direction?.change_pct ?? -1e9) - (a.direction?.change_pct ?? -1e9));
    if (sort === "volume") list.sort((a, b) => vol(b) - vol(a));
    if (sort === "name") list.sort((a, b) => a.label.localeCompare(b.label));
    return list;
  }, [t, sort]);
  const skipped = t ? t.weeks.filter((w) => !w.ok) : [];

  return (
    <>
      <PageHeader
        title="Market Intelligence"
        subtitle="Weekly demand per skill area, momentum, a 4-week forecast, India eligibility and how long jobs stay open"
      />

      {t && !t.enough_history ? (
        <Banner tone="info" icon="clock">
          {t.note ?? "Not enough history yet"}. Direction appears after 8 complete weeks of daily records ({t.history_days} of {t.needed_days} days so far); until then the lines show raw weekly counts.
        </Banner>
      ) : null}
      {skipped.length ? (
        <p className="m-0 -mt-2 text-xs text-muted">
          Data health: {skipped.length} of {t?.weeks.length} weeks had gaps and are shown but not counted ({skipped.map((w) => `${formatDate(w.week)}${w.note ? `: ${w.note}` : ""}`).join("; ")}).
        </p>
      ) : null}

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        <div className="xl:col-span-2"><WeeklyOpeningsCard link={false} /></div>
        <EligibilityMixCard />
      </div>

      <Card padded={false} className="overflow-hidden">
        <div className="p-5 sm:p-6 pb-4">
          <CardHeader
            title="Skill-area momentum"
            subtitle="New tech openings per week (12 weeks). Change = last 4 weeks vs the 4 before. Dashed line: 4-week average; hollow dot: week not counted."
            action={<Segmented<Sort> label="Sort momentum" value={sort} onChange={setSort} options={[{ value: "change", label: "Change" }, { value: "volume", label: "Volume" }, { value: "name", label: "A–Z" }]} />}
          />
        </div>
        {trends.isLoading ? <div className="px-6 pb-6"><LoadingRows rows={6} /></div> : null}
        {trends.isError ? <div className="px-6 pb-6"><ErrorState error={trends.error} onRetry={() => trends.refetch()} /></div> : null}
        {t && rows.length === 0 ? <p className="m-0 px-6 pb-6 text-sm text-muted">No complete week recorded yet.</p> : null}
        {rows.length ? (
          <div className="relative overflow-x-auto">
            <table className="w-full min-w-[880px] border-collapse text-sm">
              <thead>
                <tr>
                  <th scope="col" className={thCls}>Skill area</th>
                  <th scope="col" className={`${thCls} w-[240px]`}>12-week trend</th>
                  <th scope="col" className={`${thCls} text-right`}>Last counted week</th>
                  <th scope="col" className={`${thCls} text-right`}>Change</th>
                  <th scope="col" className={`${thCls} text-right`}>{forecastLive ? "Next 4 weeks (range)" : "Forecast"}</th>
                  <th scope="col" className={thCls}><span className="sr-only">Jobs</span></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((f) => {
                  const last = lastCounted(f);
                  const pct = f.direction?.change_pct;
                  const fr = forecastLive ? fc.data!.families.find((x) => x.role_family === f.role_family) : undefined;
                  return (
                    <tr key={f.role_family} className="hover:bg-hover">
                      <td className={`${tdCls} font-bold`}>{f.label}</td>
                      <td className={tdCls}>
                        <Sparkline values={f.weeks.map((w) => w.raw_new_openings)} avg={f.weeks.map((w) => w.avg4)} okMask={f.weeks.map((w) => w.ok)} height={40} label={`${f.label}: weekly new openings, last 12 weeks`} />
                      </td>
                      <td className={`${tdCls} text-right tnum`}>{last ? last.raw_new_openings.toLocaleString() : "—"}</td>
                      <td className={`${tdCls} text-right`}>
                        {pct != null ? <Badge tone={pct > 0 ? "success" : pct < 0 ? "danger" : "neutral"}>{pct > 0 ? "▲" : pct < 0 ? "▼" : "•"} {Math.abs(pct)}%</Badge> : <span className="text-xs text-muted">not enough history</span>}
                      </td>
                      <td className={`${tdCls} text-right tnum whitespace-nowrap`}>
                        {fr ? <><strong>~{Math.round(fr.total).toLocaleString()}</strong> <span className="text-xs text-muted">({Math.round(fr.low).toLocaleString()}–{Math.round(fr.high).toLocaleString()})</span></> : <span className="text-xs text-muted">—</span>}
                      </td>
                      <td className={`${tdCls} text-right`}>
                        <Link to={`/jobs?role=${f.role_family}&unique=1`} className="text-[13px] font-semibold text-brand no-underline hover:underline whitespace-nowrap">Jobs</Link>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : null}
        <div className="px-5 sm:px-6 py-4 border-t border-line">
          {fc.isError ? <ErrorState error={fc.error} compact /> : <ForecastNote fc={fc.data} />}
        </div>
      </Card>

      <div className="grid grid-cols-1 xl:grid-cols-5 gap-4 items-start">
        <Card className="xl:col-span-3 flex flex-col gap-4">
          <CardHeader
            title="How long tech jobs stay open"
            subtitle={`Jobs that left their board in the last ${ttf.data?.window_days ?? 90} days · dot = median, bar = up to the day 3 in 4 are gone`}
          />
          {ttf.isLoading ? <LoadingRows rows={5} /> : null}
          {ttf.isError ? <ErrorState error={ttf.error} compact onRetry={() => ttf.refetch()} /> : null}
          {ttf.data ? (
            <>
              <RangeRows rows={[{ role_family: "_all", label: "All tech", ...ttf.data.all_tech }, ...ttf.data.families].map((r) => ({
                key: r.role_family, label: r.label, median: r.enough ? r.median_days : null, p75: r.enough ? r.p75_days : null,
                note: r.note ?? `only ${r.closed} closed`,
              }))} />
              <div className="relative overflow-x-auto">
                <table className="w-full text-sm border-collapse">
                  <thead>
                    <tr>
                      <th scope="col" className={thCls}>Skill area</th>
                      <th scope="col" className={`${thCls} text-right`}>Closed jobs</th>
                      <th scope="col" className={`${thCls} text-right`}>Companies</th>
                      <th scope="col" className={thCls}>Reach out</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[{ role_family: "_all", label: "All tech", ...ttf.data.all_tech }, ...ttf.data.families].map((r) => (
                      <tr key={r.role_family} className={r.role_family === "_all" ? "font-bold" : ""}>
                        <td className={tdCls}>{r.label}</td>
                        <td className={`${tdCls} text-right tnum`}>{r.closed.toLocaleString()}</td>
                        <td className={`${tdCls} text-right tnum`}>{r.companies ?? "—"}</td>
                        <td className={`${tdCls} text-muted font-normal`}>
                          {r.enough && r.reach_out_days != null ? `Within ${r.reach_out_days} day${r.reach_out_days === 1 ? "" : "s"} to catch 3 in 4` : r.note}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {ttf.data.sources_note ? <p className="m-0 text-xs text-muted">{ttf.data.sources_note}.</p> : null}
            </>
          ) : null}
        </Card>
        <Card className="xl:col-span-2 flex flex-col gap-4">
          <CardHeader title="Open tech jobs by skill area" subtitle="Right now, all assessed jobs (AI role family)" />
          {facets.isLoading ? <LoadingRows rows={6} /> : null}
          {facets.isError ? <ErrorState error={facets.error} compact /> : null}
          {facets.data ? (
            <RankList items={[...facets.data.role_family].sort((a, b) => b.count - a.count).slice(0, 10).map((r) => ({
              key: r.name, label: <Link to={`/jobs?role=${r.name}`} className="text-ink no-underline hover:text-brand">{label(ROLE_FAMILY_LABELS, r.name)}</Link>, value: r.count,
            }))} />
          ) : null}
        </Card>
      </div>
    </>
  );
}
