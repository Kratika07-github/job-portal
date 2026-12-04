import { Link, useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { useState } from "react";

import {
  fetchCommandCenter,
  fetchPipelineGap,
  fetchSegments,
  type CommandCenter as CC,
  type Opportunity,
  type PipelineGap,
  type SegmentDim,
  type SegmentRow,
} from "../api";
import { Card, ErrorBox, Loading, PageHeader, SectionTitle } from "../components/ui";
import { formatDate } from "../lib/format";
import { FAMILY_LABELS, familyLabel } from "../lib/labels";

// Global Demand Command Center (System 1 plan, section 9): the funnel System 1 is judged on, demand per skill area
// and country, and the top of the investigation queue. Read only; every signed-in user.

const FIT = "#006B6B"; // Eligible + Likely: brand teal (strong against REST in light, CVD safe by lightness)
const REST = "#A7D8D2"; // the other unique openings: light teal
const DAYS = [7, 14, 30, 90];
const OFFSHORE: { value: string; label: string }[] = [
  { value: "", label: "Any" },
  { value: "fits", label: "Offshore fits (Eligible + Likely)" },
  { value: "Eligible", label: "Eligible" },
  { value: "Likely", label: "Likely" },
  { value: "Unconfirmed", label: "Unconfirmed" },
  { value: "Review", label: "Review" },
  { value: "Location limited", label: "Location limited" },
  { value: "Restricted", label: "Restricted" },
  { value: "unassessed", label: "Not checked yet" },
];
const select = "w-full min-w-0 min-h-11 box-border px-3 border border-line-strong rounded-lg text-sm bg-white";
const n = (v: number) => v.toLocaleString();
const pct = (a: number, b: number) => (b ? `${Math.round((100 * a) / b)}%` : "—");

export default function CommandCenter() {
  const [params, setParams] = useSearchParams();
  const days = Number(params.get("days")) || 30;
  const roleFamily = params.get("family") ?? "";
  const country = params.get("country") ?? "";
  const source = params.get("source") ?? "";
  const offshore = params.get("offshore") ?? "";
  const update = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    setParams(next, { replace: true });
  };
  const q = useQuery({
    queryKey: ["command-center", { days, roleFamily, country, source, offshore }],
    queryFn: () => fetchCommandCenter({ days, roleFamily, country, source, offshore }),
    placeholderData: keepPreviousData,
    staleTime: 10 * 60_000, // heavy and changes hourly; a save refreshes it anyway (main.tsx)
  });
  const d = q.data;
  const filtered = !!(roleFamily || country || source || offshore);

  return (
    <>
      <PageHeader
        title="Command Center"
        subtitle={d ? `Unique tech openings first seen ${formatDate(d.since)} – ${formatDate(d.today)}` : "Where the demand is, and how much of it we can serve"}
      />

      <OffersCard />

      <section aria-label="Filters" className="bg-white border border-line rounded-xl p-4 flex flex-wrap items-end gap-4">
        <Field id="cc-days" label="Period">
          <select id="cc-days" value={days} onChange={(e) => update("days", e.target.value === "30" ? "" : e.target.value)} className={select}>
            {DAYS.map((x) => (
              <option key={x} value={x}>
                Last {x} days
              </option>
            ))}
          </select>
        </Field>
        <Field id="cc-family" label="Skill area">
          <select id="cc-family" value={roleFamily} onChange={(e) => update("family", e.target.value)} className={select}>
            <option value="">All skill areas</option>
            {Object.entries(FAMILY_LABELS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </Field>
        <Field id="cc-country" label="Country">
          <select id="cc-country" value={country} onChange={(e) => update("country", e.target.value)} className={select}>
            <option value="">All countries</option>
            {(d?.facets.countries ?? []).map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
            <option value="unknown">Not known</option>
          </select>
        </Field>
        <Field id="cc-source" label="Source">
          <select id="cc-source" value={source} onChange={(e) => update("source", e.target.value)} className={select}>
            <option value="">All sources</option>
            {(d?.facets.sources ?? []).map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </Field>
        <Field id="cc-off" label="India eligibility">
          <select id="cc-off" value={offshore} onChange={(e) => update("offshore", e.target.value)} className={select}>
            {OFFSHORE.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </Field>
        {filtered ? (
          <button
            type="button"
            onClick={() => setParams(days === 30 ? {} : { days: String(days) }, { replace: true })}
            className="min-h-11 px-3 text-sm font-semibold text-brand bg-transparent border-0 cursor-pointer"
          >
            Clear filters
          </button>
        ) : null}
      </section>

      {q.isError ? <ErrorBox error={q.error} /> : null}
      {q.isLoading ? <Loading /> : null}
      {d ? <Body d={d} filtered={filtered} /> : null}
    </>
  );
}

function Field({ id, label, children }: { id: string; label: string; children: React.ReactNode }) {
  return (
    <div className="flex-[1_1_150px] min-w-0 flex flex-col gap-1.5">
      <label htmlFor={id} className="text-[13px] font-medium text-body">
        {label}
      </label>
      {children}
    </div>
  );
}

function Body({ d, filtered }: { d: CC; filtered: boolean }) {
  const confirmed = d.buyer_confirmed;
  return (
    <>
      <section aria-label="Demand funnel" className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-4">
        <Tile label="Market signals" value={n(d.market_signals)} hint="postings seen (every board and repost)" />
        <Tile
          label="Unique openings"
          value={n(d.unique_openings)}
          hint={`${pct(d.unique_openings, d.market_signals)} of the postings are real, separate openings`}
        />
        <Tile
          label="Potential offshore fits"
          value={n(d.offshore_fits)}
          hint={`${d.fit_rate_pct ?? "—"}% of openings: ${n(d.offshore_eligible)} Eligible, ${n(d.offshore_fits - d.offshore_eligible)} Likely`}
        />
        <Tile
          label="Buyer-confirmed openings"
          value={n(confirmed.positions_known)}
          hint={`${confirmed.requirements} open requirement${confirmed.requirements === 1 ? "" : "s"}${
            confirmed.positions_unknown ? `, ${confirmed.positions_unknown} without a number` : ""
          }`}
          link="/requirements?status=active"
        />
      </section>
      {filtered ? (
        <p className="m-0 -mt-3 text-xs text-muted">
          Country, source and India eligibility narrow the first three numbers; buyer-confirmed openings and the queue follow the
          skill area only.
        </p>
      ) : null}

      <div className="flex flex-wrap gap-4">
        <Card className="flex-[2_1_480px] min-w-0 flex flex-col gap-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <SectionTitle>Demand by skill area</SectionTitle>
            <Legend />
          </div>
          <FamilyBars rows={d.by_role_family} />
        </Card>

        <Card className="flex-[1_1_300px] min-w-0 flex flex-col gap-3">
          <SectionTitle>By country</SectionTitle>
          {d.country_known_pct != null && d.country_known_pct < 80 ? (
            <p className="m-0 text-xs text-warning">
              Country is known for {d.country_known_pct}% of these openings: it is saved from 2 Dec 2026, so older openings show as “Not
              known”.
            </p>
          ) : null}
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="text-left text-muted text-xs uppercase tracking-wide">
                <th scope="col" className="py-1.5 pr-2 font-semibold">Country</th>
                <th scope="col" className="py-1.5 px-2 font-semibold text-right">Openings</th>
                <th scope="col" className="py-1.5 pl-2 font-semibold text-right">Offshore fits</th>
              </tr>
            </thead>
            <tbody>
              {d.by_country.map((c) => (
                <tr key={c.country} className="border-t border-line-soft">
                  <td className="py-1.5 pr-2">{c.country === "unknown" ? <span className="text-muted">Not known</span> : c.country}</td>
                  <td className="py-1.5 px-2 text-right tabular-nums">{n(c.openings)}</td>
                  <td className="py-1.5 pl-2 text-right tabular-nums">{n(c.offshore_fits)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      </div>

      <SegmentsCard />

      <Card className="flex flex-col gap-4">
        <div className="flex flex-wrap items-baseline justify-between gap-3">
          <SectionTitle>Priority investigation queue</SectionTitle>
          <span className="text-sm text-muted">
            {n(d.opportunities.open)} open · {n(d.opportunities.prioritized)} prioritized · {n(d.opportunities.past_clients)} past clients hiring again ·{" "}
            <Link to="/opportunities" className="text-brand font-semibold">
              all opportunities
            </Link>
          </span>
        </div>
        {d.queue.length === 0 ? (
          <p className="m-0 text-sm text-muted">No open opportunities here.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] border-collapse text-sm">
              <thead>
                <tr className="text-left text-muted text-xs uppercase tracking-wide">
                  <th scope="col" className="py-2 pr-2 font-semibold">Company</th>
                  <th scope="col" className="p-2 font-semibold">Skill area</th>
                  <th scope="col" className="p-2 font-semibold">Score</th>
                  <th scope="col" className="p-2 font-semibold">Why it is worth pursuing</th>
                  <th scope="col" className="py-2 pl-2 font-semibold">Next step</th>
                </tr>
              </thead>
              <tbody>
                {d.queue.map((o) => (
                  <QueueRow key={o.id} o={o} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}

function Tile({ label, value, hint, link }: { label: string; value: string; hint: string; link?: string }) {
  const body = (
    <>
      <span className="text-[13px] text-muted font-medium">{label}</span>
      <span className="font-display text-[32px] font-semibold leading-none">{value}</span>
      <span className="text-xs text-muted">{hint}</span>
    </>
  );
  const cls = "bg-white border border-line rounded-xl p-5 flex flex-col gap-2 no-underline text-ink";
  return link ? (
    <Link to={link} className={`${cls} hover:border-brand`}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  );
}

function Legend() {
  return (
    <ul className="m-0 p-0 list-none flex flex-wrap gap-4 text-xs text-body">
      <li className="flex items-center gap-1.5">
        <span aria-hidden="true" className="inline-block w-3 h-3 rounded-sm" style={{ background: FIT }} />
        Offshore fits (Eligible + Likely)
      </li>
      <li className="flex items-center gap-1.5">
        <span aria-hidden="true" className="inline-block w-3 h-3 rounded-sm" style={{ background: REST }} />
        Other unique openings
      </li>
    </ul>
  );
}

/** One bar per skill area: offshore fits + the rest = unique openings. Numbers beside each bar (no color-only reading). */
function FamilyBars({ rows }: { rows: CC["by_role_family"] }) {
  if (rows.length === 0) return <p className="m-0 text-sm text-muted">No openings in this period.</p>;
  const max = Math.max(...rows.map((r) => r.openings));
  return (
    <ol className="m-0 p-0 list-none flex flex-col gap-3" aria-label="Unique openings and offshore fits per skill area">
      {rows.map((r) => {
        const fitW = (r.offshore_fits / max) * 100;
        const restW = ((r.openings - r.offshore_fits) / max) * 100;
        const tip = `${familyLabel(r.role_family)}: ${r.openings} unique openings, ${r.offshore_fits} offshore fits (${r.eligible} Eligible)${
          r.confirmed_positions ? `, ${r.confirmed_positions} buyer-confirmed positions` : ""
        }`;
        return (
          <li key={r.role_family} className="grid grid-cols-[150px_1fr_auto] items-center gap-3 text-sm" title={tip}>
            <span className="truncate">{familyLabel(r.role_family)}</span>
            <span className="flex h-3 items-stretch gap-[2px]" role="img" aria-label={tip}>
              {r.offshore_fits ? <span className="rounded-l-[4px]" style={{ width: `${fitW}%`, background: FIT }} /> : null}
              {r.openings - r.offshore_fits ? (
                <span className={`rounded-r-[4px] ${r.offshore_fits ? "" : "rounded-l-[4px]"}`} style={{ width: `${restW}%`, background: REST }} />
              ) : null}
            </span>
            <span className="text-xs text-muted tabular-nums whitespace-nowrap">
              <span className="font-semibold text-ink">{n(r.openings)}</span> · {n(r.offshore_fits)} fit
              {r.confirmed_positions ? ` · ${r.confirmed_positions} confirmed` : ""}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

function QueueRow({ o }: { o: Opportunity }) {
  return (
    <tr className="border-t border-line-soft align-top">
      <td className="py-2.5 pr-2">
        <Link to={`/opportunities?company=${encodeURIComponent(o.company ?? o.company_key)}`} className="font-semibold text-brand">
          {o.company ?? o.company_key}
        </Link>
        <div className="flex flex-wrap gap-1 mt-1">
          {o.past_client ? <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-brand-soft text-brand-dark">Past client</span> : null}
          {o.demand_kind === "client_demand" ? <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-line-soft text-body">Staffing</span> : null}
        </div>
      </td>
      <td className="p-2 whitespace-nowrap">{familyLabel(o.role_family)}</td>
      <td className="p-2 whitespace-nowrap tabular-nums">
        {o.score ?? "—"} <span className="text-xs text-muted">/ {o.score_max_now}</span>
      </td>
      <td className="p-2 text-body">{o.why ?? "—"}</td>
      <td className="py-2.5 pl-2 text-body">{o.next_action ?? "—"}</td>
    </tr>
  );
}

const STAGE_LABELS: Record<string, string> = {
  confirmed: "Confirmed, no profiles yet",
  submitted: "Profiles submitted",
  interview: "Interview",
};

/** Plan section 12: offers this month vs the target, the open buyer-confirmed pipeline, and what to do about the gap. */
function OffersCard() {
  const q = useQuery({ queryKey: ["pipeline-gap"], queryFn: fetchPipelineGap, staleTime: 10 * 60_000 });
  if (q.isError) return <ErrorBox error={q.error} />;
  if (!q.data) return <Loading label="Loading the offers forecast…" />;
  const g: PipelineGap = q.data;
  const month = new Date(`${g.month}-01T00:00:00Z`).toLocaleDateString("en-IN", { month: "long", year: "numeric", timeZone: "UTC" });
  const scale = Math.max(g.target, g.forecast, 1);
  const tip = `${g.achieved} offers so far + ${g.expected_from_pipeline} expected from the pipeline (likely ${g.range[0]}–${g.range[1]}) against a target of ${g.target}`;
  return (
    <Card className="flex flex-col gap-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <SectionTitle>Offers: {month}</SectionTitle>
        <span className="text-xs text-muted">{g.days_left} days left this month</span>
      </div>

      <div className="grid grid-cols-[repeat(auto-fit,minmax(170px,1fr))] gap-4">
        <Big label="Target" value={g.target} hint="offers this month" />
        <Big label="Offers so far" value={g.achieved} hint="offer steps this month" />
        <Big
          label="Expected from pipeline"
          value={g.expected_from_pipeline}
          hint={`likely ${g.range[0]}–${g.range[1]} · ${g.positions_open} open positions`}
        />
        <Big
          label="Gap"
          value={g.gap}
          hint={g.gap ? `≈ ${g.openings_needed} more confirmed openings needed (each ≈ ${Math.round(g.p_new_opening * 100)}% to an offer)` : "target covered"}
          tone={g.gap ? "warn" : "good"}
        />
      </div>

      <figure className="m-0 flex flex-col gap-1.5">
        <div className="relative h-3 rounded-[4px] bg-line-soft overflow-hidden flex gap-[2px]" role="img" aria-label={tip} title={tip}>
          {g.achieved ? <span style={{ width: `${(g.achieved / scale) * 100}%`, background: FIT }} /> : null}
          {g.expected_from_pipeline ? <span style={{ width: `${(g.expected_from_pipeline / scale) * 100}%`, background: REST }} /> : null}
          <span aria-hidden="true" className="absolute top-0 bottom-0 w-[2px] bg-ink" style={{ left: `calc(${(g.target / scale) * 100}% - 2px)` }} />
        </div>
        <figcaption className="flex flex-wrap gap-4 text-xs text-body">
          <span className="flex items-center gap-1.5">
            <span aria-hidden="true" className="inline-block w-3 h-3 rounded-sm" style={{ background: FIT }} />
            Offers so far
          </span>
          <span className="flex items-center gap-1.5">
            <span aria-hidden="true" className="inline-block w-3 h-3 rounded-sm" style={{ background: REST }} />
            Expected from open requirements
          </span>
          <span className="flex items-center gap-1.5">
            <span aria-hidden="true" className="inline-block w-[2px] h-3 bg-ink" />
            Target
          </span>
        </figcaption>
      </figure>

      <p className={`m-0 text-xs ${g.calibration.state === "assumptions" ? "text-warning" : "text-muted"}`}>
        {g.calibration.note} {g.timing_note}
        {g.positions_estimated
          ? ` ${g.positions_estimated} requirement${g.positions_estimated === 1 ? " has" : "s have"} no position count and ${g.positions_estimated === 1 ? "counts" : "count"} as 1.`
          : ""}
      </p>

      {g.recommendations.length ? (
        <div className="flex flex-col gap-2">
          <span className="text-xs font-semibold uppercase tracking-wide text-muted">What to do now</span>
          <ol className="m-0 pl-5 flex flex-col gap-2 text-sm">
            {g.recommendations.map((r) => (
              <li key={r.kind}>
                <Link to={r.link} className="font-semibold text-brand">
                  {r.title}
                </Link>
                {r.detail ? <span className="block text-xs text-muted">{r.detail}</span> : null}
              </li>
            ))}
          </ol>
        </div>
      ) : null}

      <details className="text-sm">
        <summary className="cursor-pointer font-semibold text-body">
          Open pipeline: {g.pipeline.length} confirmed requirement{g.pipeline.length === 1 ? "" : "s"} · chance per stage:{" "}
          {(["confirmed", "submitted", "interview"] as const).map((st) => `${STAGE_LABELS[st].split(",")[0].toLowerCase()} ${Math.round(g.probabilities[st].p * 100)}%`).join(" · ")}
        </summary>
        {g.pipeline.length === 0 ? (
          <p className="m-0 mt-2 text-sm text-muted">
            No open buyer-confirmed requirements. Add them on the <Link to="/requirements" className="text-brand font-semibold">Requirements</Link> page
            when a buyer tells you what they need.
          </p>
        ) : (
          <div className="overflow-x-auto mt-2">
            <table className="w-full min-w-[720px] border-collapse text-sm">
              <thead>
                <tr className="text-left text-muted text-xs uppercase tracking-wide">
                  <th scope="col" className="py-1.5 pr-2 font-semibold">Requirement</th>
                  <th scope="col" className="p-1.5 font-semibold">Stage</th>
                  <th scope="col" className="p-1.5 font-semibold text-right">Open positions</th>
                  <th scope="col" className="p-1.5 font-semibold text-right">Chance each</th>
                  <th scope="col" className="py-1.5 pl-2 font-semibold text-right">Expected offers</th>
                </tr>
              </thead>
              <tbody>
                {g.pipeline.map((i) => (
                  <tr key={i.requirement_id} className="border-t border-line-soft">
                    <td className="py-1.5 pr-2">
                      <Link to={`/requirements?status=all&open=${i.requirement_id}`} className="text-brand font-semibold">
                        {i.company}
                      </Link>{" "}
                      <span className="text-body">{i.title}</span>
                      {i.stale ? <span className="ml-1.5 text-xs text-orange">no activity {">"}45 days</span> : null}
                    </td>
                    <td className="p-1.5 whitespace-nowrap">{STAGE_LABELS[i.stage]}</td>
                    <td className="p-1.5 text-right tabular-nums">
                      {i.q}
                      {i.positions_estimated ? <span className="text-xs text-muted"> (not given)</span> : null}
                    </td>
                    <td className="p-1.5 text-right tabular-nums">{Math.round(i.p * 100)}%</td>
                    <td className="py-1.5 pl-2 text-right tabular-nums font-semibold">{i.expected}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </details>
    </Card>
  );
}

function Big({ label, value, hint, tone }: { label: string; value: number; hint: string; tone?: "warn" | "good" }) {
  const color = tone === "warn" ? "text-danger" : tone === "good" ? "text-success" : "text-ink";
  return (
    <div className="flex flex-col gap-1">
      <span className="text-[13px] text-muted font-medium">{label}</span>
      <span className={`font-display text-[32px] font-semibold leading-none tabular-nums ${color}`}>{value}</span>
      <span className="text-xs text-muted">{hint}</span>
    </div>
  );
}

const DIM_LABELS: Record<SegmentDim, string> = {
  role_family: "Skill area",
  country: "Country",
  client_type: "Client type",
  engagement: "Engagement",
};
const ENGAGEMENT_TEXT: Record<string, string> = {
  permanent: "Permanent",
  contract: "Contract",
  contract_to_hire: "Contract to hire",
  freelance: "Freelance",
  part_time: "Part time",
  internship: "Internship",
};

/** Plan 5.1 / 5.2: where verified demand and offers come from, per segment (not where most postings are). */
function SegmentsCard() {
  const [by, setBy] = useState<SegmentDim[]>(["role_family", "client_type"]);
  const [days, setDays] = useState(90);
  const q = useQuery({
    queryKey: ["segments", { days, by }],
    queryFn: () => fetchSegments(days, by),
    placeholderData: keepPreviousData,
    staleTime: 10 * 60_000, // heavy and changes hourly; a save refreshes it anyway (main.tsx)
  });
  const d = q.data;
  const toggle = (dim: SegmentDim) =>
    setBy((cur) => (cur.includes(dim) ? (cur.length > 1 ? cur.filter((x) => x !== dim) : cur) : cur.length < 3 ? [...cur, dim] : cur));
  const label = (dim: SegmentDim, v: string | undefined) => {
    if (!v || v === "unknown") return <span className="text-muted">Not known</span>;
    if (dim === "role_family") return familyLabel(v);
    if (dim === "client_type") return d?.client_types[v] ?? v;
    if (dim === "engagement") return ENGAGEMENT_TEXT[v] ?? v.replace(/_/g, " ");
    return v;
  };
  const rate = (v: number | null | undefined) =>
    v == null ? <span className="text-muted" title={`Shown from ${d?.notes.min_n ?? 5} on`}>—</span> : `${v}%`;
  const sales = !!d?.sales_by_ok;

  return (
    <Card className="flex flex-col gap-4">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <SectionTitle>Segments: where demand and offers come from</SectionTitle>
        <label className="flex items-center gap-2 text-sm text-body">
          Period
          <select value={days} onChange={(e) => setDays(Number(e.target.value))} className="min-h-9 px-2 border border-line-strong rounded-lg text-sm bg-white">
            <option value={30}>Last 30 days</option>
            <option value={90}>Last 90 days</option>
          </select>
        </label>
      </div>
      <fieldset className="m-0 p-0 border-0 flex flex-wrap items-center gap-2 text-sm">
        <legend className="sr-only">Group by</legend>
        <span className="text-muted mr-1">Group by (1–3):</span>
        {(Object.keys(DIM_LABELS) as SegmentDim[]).map((dim) => {
          const on = by.includes(dim);
          return (
            <button
              key={dim}
              type="button"
              aria-pressed={on}
              onClick={() => toggle(dim)}
              disabled={!on && by.length >= 3}
              className={`min-h-9 px-3 rounded-full border text-sm font-semibold disabled:opacity-40 ${
                on ? "bg-brand-soft text-brand-dark border-brand" : "bg-white text-body border-line-strong"
              }`}
            >
              {DIM_LABELS[dim]}
            </button>
          );
        })}
      </fieldset>
      {q.isError ? <ErrorBox error={q.error} /> : null}
      {!d ? <Loading /> : null}
      {d ? (
        <>
          <p className="m-0 text-xs text-muted">
            Sorted by offers, then buyer-confirmed requirements, then offshore fits: plan 5.2 puts sales time where verified openings
            and offers come from, not where most postings are.
            {d.notes.client_type_known_pct != null && by.includes("client_type")
              ? ` Client type comes from the target lists: known for ${d.notes.client_type_known_pct}% of openings.`
              : ""}
            {d.notes.engagement_known_pct != null && by.includes("engagement")
              ? ` Engagement is stored from 2 Dec 2026: known for ${d.notes.engagement_known_pct}% of openings.`
              : ""}
            {d.notes.country_known_pct != null && by.includes("country") ? ` Country known for ${d.notes.country_known_pct}%.` : ""}
            {!sales ? " Sales results are kept per company and skill area only, so they are not shown when grouping by country or engagement." : ""}
          </p>
          <div className="overflow-x-auto max-h-[520px] overflow-y-auto">
            <table className="w-full min-w-[860px] border-collapse text-sm">
              <thead className="sticky top-0 bg-white">
                <tr className="text-left text-muted text-xs uppercase tracking-wide">
                  {d.by.map((dim) => (
                    <th key={dim} scope="col" className="py-2 pr-2 font-semibold">
                      {DIM_LABELS[dim]}
                    </th>
                  ))}
                  <th scope="col" className="p-2 font-semibold text-right">Openings</th>
                  <th scope="col" className="p-2 font-semibold text-right">Offshore fits</th>
                  <th scope="col" className="p-2 font-semibold text-right">Accounts</th>
                  {sales ? (
                    <>
                      <th scope="col" className="p-2 font-semibold text-right" title="Companies we contacted · share that replied">Contacted · replied</th>
                      <th scope="col" className="p-2 font-semibold text-right">Requirements</th>
                      <th scope="col" className="py-2 pl-2 font-semibold text-right">Offers</th>
                    </>
                  ) : null}
                </tr>
              </thead>
              <tbody>
                {d.rows.length === 0 ? (
                  <tr>
                    <td colSpan={d.by.length + (sales ? 6 : 3)} className="py-3 text-muted">
                      No openings or sales records in this period.
                    </td>
                  </tr>
                ) : null}
                {d.rows.map((r: SegmentRow) => (
                  <tr key={d.by.map((dim) => r.segment[dim]).join("|")} className="border-t border-line-soft">
                    {d.by.map((dim) => (
                      <td key={dim} className="py-2 pr-2">
                        {label(dim, r.segment[dim])}
                      </td>
                    ))}
                    <td className="p-2 text-right tabular-nums">{n(r.openings)}</td>
                    <td className="p-2 text-right tabular-nums">
                      {n(r.offshore_fits)}
                      <span className="text-xs text-muted"> {r.fit_rate == null ? "" : `(${r.fit_rate}%)`}</span>
                    </td>
                    <td className="p-2 text-right tabular-nums" title={`${r.accounts_with_fits} with an offshore fit`}>
                      {n(r.accounts)}
                    </td>
                    {sales ? (
                      <>
                        <td className="p-2 text-right tabular-nums">
                          {r.contacted ?? 0} · {rate(r.response_rate)}
                        </td>
                        <td className="p-2 text-right tabular-nums">{r.requirements ?? 0}</td>
                        <td className="py-2 pl-2 text-right tabular-nums font-semibold">{r.offers ?? 0}</td>
                      </>
                    ) : null}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : null}
    </Card>
  );
}
