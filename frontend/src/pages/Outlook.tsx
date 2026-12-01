import { useQuery } from "@tanstack/react-query";

import {
  fetchOutlookForecast,
  fetchOutlookTrends,
  fetchTimeToFill,
  type OutlookFamily,
  type OutlookForecast,
  type OutlookWeekHealth,
} from "../api";
import { Card, ErrorBox, Loading, PageHeader } from "../components/ui";
import { formatDate } from "../lib/format";

// Agent 5 (Demand Forecast) v0: weekly hiring per skill area and how long jobs stay open. Counts and direction
// only, no prediction yet (design doc, 1 Dec). Weeks with gaps, low coverage or a rules change are shown but never
// counted, so a broken fetch is never read as a hiring drop.

const W = 220;
const H = 56;

function Sparkline({ f }: { f: OutlookFamily }) {
  const vals = f.weeks.map((w) => w.raw_new_openings);
  const max = Math.max(1, ...vals);
  const step = f.weeks.length > 1 ? W / (f.weeks.length - 1) : 0;
  const x = (i: number) => i * step;
  const y = (v: number) => H - 4 - (v / max) * (H - 12);
  // the line joins healthy weeks only; a bad week breaks it and gets a hollow grey dot
  const segments: string[] = [];
  let current = "";
  f.weeks.forEach((w, i) => {
    if (w.ok) current += `${current ? "L" : "M"}${x(i).toFixed(1)} ${y(w.raw_new_openings).toFixed(1)}`;
    else if (current) {
      segments.push(current);
      current = "";
    }
  });
  if (current) segments.push(current);
  const avg = f.weeks.map((w, i) => (w.avg4 != null ? `${x(i).toFixed(1)} ${y(w.avg4).toFixed(1)}` : null));
  const avgPath = avg.reduce<string>((p, pt) => (pt ? `${p}${p ? "L" : "M"}${pt}` : p), "");
  return (
    <svg viewBox={`-4 0 ${W + 8} ${H}`} className="w-full h-14" role="img" aria-label={`${f.label}: weekly new openings`}>
      {avgPath ? <path d={avgPath} fill="none" stroke="#98A2B3" strokeWidth="1.25" strokeDasharray="3 3" /> : null}
      {segments.map((d) => (
        <path key={d} d={d} fill="none" stroke="#1d4ed8" strokeWidth="2" strokeLinejoin="round" />
      ))}
      {f.weeks.map((w, i) =>
        w.ok ? (
          <circle key={w.week} cx={x(i)} cy={y(w.raw_new_openings)} r="2.5" fill="#1d4ed8">
            <title>{`Week of ${formatDate(w.week)}: ${w.raw_new_openings} new openings`}</title>
          </circle>
        ) : (
          <circle key={w.week} cx={x(i)} cy={y(w.raw_new_openings)} r="3" fill="white" stroke="#98A2B3" strokeWidth="1.25">
            <title>{`Week of ${formatDate(w.week)}: not counted (incomplete week)`}</title>
          </circle>
        ),
      )}
    </svg>
  );
}

function Direction({ f }: { f: OutlookFamily }) {
  const d = f.direction;
  if (!d) return <span className="text-xs text-muted">Not enough history</span>;
  const pct = d.change_pct == null ? "" : ` ${d.change_pct > 0 ? "+" : ""}${d.change_pct}%`;
  const cls =
    d.label === "up" ? "bg-[#E7F6EC] text-[#11692F]" : d.label === "down" ? "bg-[#FEF3F2] text-[#B42318]" : "bg-[#F2F4F7] text-body";
  const arrow = d.label === "up" ? "↑" : d.label === "down" ? "↓" : "→";
  return (
    <span className={`px-2 py-0.5 rounded-md text-xs font-semibold ${cls}`} title="Last 4 weeks vs the 4 weeks before">
      {arrow}
      {pct} vs previous 4 weeks
    </span>
  );
}

function WeekStrip({ weeks }: { weeks: OutlookWeekHealth[] }) {
  return (
    <div className="flex flex-wrap gap-1" aria-label="Week health">
      {weeks.map((w) => (
        <span
          key={w.week}
          title={`${formatDate(w.week)}: ${w.ok ? "counted" : w.note ?? "not counted"}`}
          className={`px-1.5 py-0.5 rounded text-[11px] ${w.ok ? "bg-[#E7F6EC] text-[#11692F]" : "bg-[#F2F4F7] text-muted"}`}
        >
          {formatDate(w.week).replace(/,?\s\d{4}$/, "")}
        </span>
      ))}
    </div>
  );
}

function ForecastLine({ f, fc }: { f: OutlookFamily; fc: OutlookForecast | undefined }) {
  const row = fc?.status === "live" ? fc.families.find((x) => x.role_family === f.role_family) : undefined;
  if (!row) return null;
  const change = row.last4 ? Math.round((100 * (row.total - row.last4)) / row.last4) : null;
  return (
    <span className="text-xs text-body" title="Forecast for the next 4 weeks; about 8 in 10 real totals fall in the range">
      Next 4 weeks: <strong>~{Math.round(row.total)}</strong> ({Math.round(row.low)}–{Math.round(row.high)})
      {change != null ? ` · ${change > 0 ? "+" : ""}${change}% vs last 4` : ""}
    </span>
  );
}

function ForecastStatus({ fc }: { fc: OutlookForecast | undefined }) {
  if (!fc) return null;
  if (fc.status === "live") {
    const bt = fc.backtest;
    return (
      <p className="m-0 text-xs text-muted">
        Forecast made {fc.week ? formatDate(fc.week) : "this week"} for the next {fc.horizon_weeks ?? 4} weeks
        {bt && bt.mae_forecast != null
          ? ` · on past data off by ${bt.mae_forecast} openings on average (simple guess: ${bt.mae_plain}); ${bt.inside_pct}% inside the range`
          : ""}
      </p>
    );
  }
  return (
    <p className="m-0 text-xs text-muted">
      {fc.note ?? "Forecast: collecting data"}. It switches on by itself once there is enough history and it beats
      the simple guess &quot;next 4 weeks = last 4 weeks&quot;.
    </p>
  );
}

export default function Outlook() {
  const trends = useQuery({ queryKey: ["outlook-trends"], queryFn: () => fetchOutlookTrends(12), staleTime: 10 * 60_000 });
  const ttf = useQuery({ queryKey: ["outlook-ttf"], queryFn: fetchTimeToFill, staleTime: 10 * 60_000 });
  const fc = useQuery({ queryKey: ["outlook-forecast"], queryFn: fetchOutlookForecast, staleTime: 10 * 60_000 });
  const t = trends.data;

  return (
    <>
      <PageHeader
        title="Demand outlook"
        subtitle="Weekly hiring per skill area, how long jobs stay open, and a 4-week forecast once there is enough history."
      />

      {t && !t.enough_history ? (
        <div role="status" className="p-4 rounded-lg bg-[#EEF2FF] border border-[#C7D2FE] text-sm text-body">
          {t.note ?? "Not enough history yet"}. The direction appears after 8 complete weeks of daily records; until
          then the lines show raw weekly counts.
        </div>
      ) : null}

      <Card className="flex flex-col gap-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="m-0 text-base font-semibold">New tech openings per week, by skill area</h2>
          <span className="text-xs text-muted">
            Solid line: weekly count · dashed: 4-week average · hollow dot: incomplete week, not counted
          </span>
        </div>
        {trends.isLoading ? <Loading /> : null}
        {trends.error ? <ErrorBox error={trends.error} /> : null}
        {t ? (
          <>
            <WeekStrip weeks={t.weeks} />
            <ForecastStatus fc={fc.data} />
            {t.families.length === 0 ? (
              <p className="m-0 text-sm text-muted">No complete week recorded yet.</p>
            ) : (
              <ul className="m-0 p-0 list-none grid gap-3 [grid-template-columns:repeat(auto-fill,minmax(260px,1fr))]">
                {t.families.map((f) => {
                  const last = [...f.weeks].reverse().find((w) => w.ok);
                  return (
                    <li key={f.role_family} className="border border-line rounded-lg p-3 flex flex-col gap-2">
                      <div className="flex items-baseline justify-between gap-2">
                        <span className="text-sm font-semibold">{f.label}</span>
                        <span className="text-xs text-muted">
                          {last ? `${last.raw_new_openings} last week` : "no complete week"}
                        </span>
                      </div>
                      <Sparkline f={f} />
                      <Direction f={f} />
                      <ForecastLine f={f} fc={fc.data} />
                    </li>
                  );
                })}
              </ul>
            )}
          </>
        ) : null}
      </Card>

      <Card className="flex flex-col gap-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="m-0 text-base font-semibold">How long tech jobs stay open</h2>
          <span className="text-xs text-muted">
            Jobs that left their board in the last {ttf.data?.window_days ?? 90} days · numbers shown from{" "}
            {ttf.data?.min_sample ?? 30} closed jobs
          </span>
        </div>
        {ttf.isLoading ? <Loading /> : null}
        {ttf.error ? <ErrorBox error={ttf.error} /> : null}
        {ttf.data?.sources_note ? <p className="m-0 text-xs text-muted">{ttf.data.sources_note}.</p> : null}
        {ttf.data ? (
          <div className="overflow-x-auto">
            <table className="w-full text-sm border-collapse">
              <thead>
                <tr className="text-left text-xs text-muted">
                  <th className="py-2 pr-4 font-medium">Skill area</th>
                  <th className="py-2 pr-4 font-medium text-right">Closed jobs</th>
                  <th className="py-2 pr-4 font-medium text-right">Companies</th>
                  <th className="py-2 pr-4 font-medium text-right">Median days open</th>
                  <th className="py-2 pr-4 font-medium text-right">3 in 4 gone by (days)</th>
                  <th className="py-2 font-medium">Reach out</th>
                </tr>
              </thead>
              <tbody>
                {[{ role_family: "_all", label: "All tech", ...ttf.data.all_tech }, ...ttf.data.families].map((r) => (
                  <tr key={r.role_family} className={`border-t border-line ${r.role_family === "_all" ? "font-semibold" : ""}`}>
                    <td className="py-2 pr-4">{r.label}</td>
                    <td className="py-2 pr-4 text-right tabular-nums">{r.closed}</td>
                    <td className="py-2 pr-4 text-right tabular-nums">{r.companies ?? "—"}</td>
                    <td className="py-2 pr-4 text-right tabular-nums">{r.median_days ?? "—"}</td>
                    <td className="py-2 pr-4 text-right tabular-nums">{r.p75_days ?? "—"}</td>
                    <td className="py-2 text-muted">
                      {r.enough && r.reach_out_days != null
                        ? `within ${r.reach_out_days} day${r.reach_out_days === 1 ? "" : "s"} to catch 3 in 4`
                        : r.note}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </Card>
    </>
  );
}
