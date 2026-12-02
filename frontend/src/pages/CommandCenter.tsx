import { Link, useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { fetchCommandCenter, type CommandCenter as CC, type Opportunity } from "../api";
import { Card, ErrorBox, Loading, PageHeader, SectionTitle } from "../components/ui";
import { formatDate } from "../lib/format";
import { FAMILY_LABELS, familyLabel } from "../lib/labels";

// Global Demand Command Center (System 1 plan, section 9): the funnel System 1 is judged on, demand per skill area
// and country, and the top of the investigation queue. Read only; every signed-in user.

const FIT = "#1d4ed8"; // Eligible + Likely (validated pair with REST: CVD and 3:1 contrast pass)
const REST = "#6a8ff5"; // the other unique openings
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
const select = "w-full min-w-0 min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white";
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
  });
  const d = q.data;
  const filtered = !!(roleFamily || country || source || offshore);

  return (
    <>
      <PageHeader
        title="Command Center"
        subtitle={d ? `Unique tech openings first seen ${formatDate(d.since)} – ${formatDate(d.today)}` : "Where the demand is, and how much of it we can serve"}
      />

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
            <p className="m-0 text-xs text-[#7A4B00]">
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
          {o.demand_kind === "client_demand" ? <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-[#F2F4F7] text-body">Staffing</span> : null}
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
