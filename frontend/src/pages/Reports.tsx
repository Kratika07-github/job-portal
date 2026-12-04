import { useEffect, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  fetchReport,
  type AnalysisReport,
  type ReportForecast,
  type ReportKind,
  type ReportMarket,
  type ReportOffshore,
  type ReportQuality,
  type ReportSales,
  type SectionError,
} from "../api";
import { Card, ErrorBox, Loading, PageHeader, SectionTitle } from "../components/ui";
import { formatDateTime, ROLE_FAMILY_LABELS } from "../lib/format";
import IntelReports from "./IntelReports";
import QualityGates from "./QualityGates";

// Reports (4 Dec): what an admin reads once a day and once a week. "Agents running?" stays on Agents Health,
// "who to call today" on the Command Center; here: what happened, what is changing, what to do about it.

const TABS = [
  { key: "daily", label: "Daily", hint: "The last 24 hours, compared with the same 24 hours last week. Updates by itself." },
  { key: "weekly", label: "Weekly", hint: "The last 7 days, compared with the 7 days before. Updates by itself." },
  { key: "scorecard", label: "Quality scorecard", hint: "Plan targets: pass or fail." },
  { key: "developer", label: "Job Intelligence report", hint: "How well the system reads each job post: is remote, contract, tech read right?" },
] as const;
type TabKey = (typeof TABS)[number]["key"];

const family = (f: string) => {
  if (ROLE_FAMILY_LABELS[f]) return ROLE_FAMILY_LABELS[f];
  const t = f.replace(/_/g, " ");
  return t.length <= 3 ? t.toUpperCase() : t.charAt(0).toUpperCase() + t.slice(1);
};
const plural = (n: number, one: string, many: string) => `${n.toLocaleString()} ${n === 1 ? one : many}`;
const num = (n: number | null | undefined) => (n == null ? "—" : n.toLocaleString());
const isError = (x: unknown): x is SectionError => !!x && typeof x === "object" && "error" in (x as object);

function day(iso: string) {
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
}

// A saved report's period: dates (older copies) or times (now).
function when(iso: string) {
  if (iso.length <= 10) return day(iso);
  return new Date(iso).toLocaleString("en-IN", { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
}

function minutesAgo(iso: string, now: number) {
  const m = Math.max(0, Math.round((now - new Date(iso).getTime()) / 60_000));
  return m < 1 ? "just now" : m === 1 ? "1 min ago" : m < 60 ? `${m} min ago` : formatDateTime(iso);
}

function Delta({ pct, now, before }: { pct: number | null | undefined; now?: number; before?: number }) {
  if (pct == null) {
    if (now && !before) return <span className="text-xs font-semibold text-[#11692F]">new</span>;
    return <span className="text-xs text-muted">no comparison</span>;
  }
  if (Math.abs(pct) < 1) return <span className="text-xs text-muted">same</span>;
  const up = pct > 0;
  return (
    <span className={`text-xs font-semibold ${up ? "text-[#11692F]" : "text-[#B42318]"}`}>
      {up ? "↑" : "↓"} {Math.abs(pct).toFixed(0)}%
    </span>
  );
}

// Nothing was recorded in the time before (the records start later): no change to show.
function NoBase() {
  return <span className="text-xs text-muted">no earlier data to compare</span>;
}

function Stat({ label, value, delta, sub }: { label: string; value: ReactNode; delta?: ReactNode; sub?: ReactNode }) {
  return (
    <div className="bg-white border border-line rounded-xl p-4 flex flex-col gap-1 min-w-0">
      <span className="text-xs text-muted">{label}</span>
      <span className="font-display text-2xl font-semibold tabular-nums">{value}</span>
      <span className="flex flex-wrap items-center gap-2">{delta}{sub ? <span className="text-xs text-muted">{sub}</span> : null}</span>
    </div>
  );
}

function Section({ title, headline, children, todo }: { title: string; headline?: ReactNode; children: ReactNode; todo?: ReactNode }) {
  return (
    <Card className="flex flex-col gap-3">
      <SectionTitle>{title}</SectionTitle>
      {headline ? <p className="m-0 text-[15px] font-medium">{headline}</p> : null}
      {children}
      {todo ? (
        <p className="m-0 px-3 py-2 rounded-lg bg-brand-soft text-sm text-brand-dark">
          <span className="font-semibold">What to do: </span>
          {todo}
        </p>
      ) : null}
    </Card>
  );
}

function Table({ head, rows }: { head: string[]; rows: ReactNode[][] }) {
  if (!rows.length) return <p className="m-0 text-sm text-muted">Nothing yet in this time.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm border-collapse">
        <thead>
          <tr>
            {head.map((h, i) => (
              <th key={h} className={`py-1.5 pr-3 font-semibold text-muted text-xs border-b border-line ${i ? "text-right" : "text-left"}`}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="border-b border-line last:border-0">
              {r.map((c, j) => (
                <td key={j} className={`py-1.5 pr-3 ${j ? "text-right tabular-nums" : ""}`}>{c}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Failed({ s }: { s: SectionError }) {
  return <p className="m-0 text-sm text-[#B42318]">This part could not be built: {s.error}</p>;
}

// ---------------------------------------------------------------- sections

function Market({ m, kind }: { m: ReportMarket; kind: ReportKind }) {
  const top = m.rising[0];
  const eng = Object.entries(m.engagement);
  const engTotal = eng.reduce((a, [, v]) => a + v, 0);
  return (
    <Section
      title="1. Market demand: what is being hired"
      headline={
        <>
          {num(m.openings)} unique openings at {plural(m.companies_hiring, "company", "companies")} {m.compared === false ? <NoBase /> : <Delta pct={m.change_pct} now={m.openings} before={m.openings_before} />}
          {m.new_companies ? <span className="text-muted"> · {plural(m.new_companies, "company", "companies")} hiring for the first time in 60 days</span> : null}
        </>
      }
      todo={top ? `${family(top.role_family)} is rising (${top.before} → ${top.openings}): line up people with these skills.` : undefined}
    >
      <div className="grid gap-4 md:grid-cols-2">
        <div className="flex flex-col gap-2">
          <h3 className="m-0 text-sm font-semibold">Skill areas</h3>
          <Table
            head={["Skill area", "Openings", "India possible", "Change"]}
            rows={m.families.map((f) => [family(f.role_family), num(f.openings), num(f.fits), m.compared === false ? <NoBase key="d" /> : <Delta key="d" pct={f.change_pct} now={f.openings} before={f.before} />])}
          />
          {m.rising.length || m.falling.length ? (
            <p className="m-0 text-xs text-muted">
              {m.rising.length ? <>Rising: {m.rising.map((f) => `${family(f.role_family)} (${f.before} → ${f.openings})`).join(", ")}. </> : null}
              {m.falling.length ? <>Falling: {m.falling.map((f) => `${family(f.role_family)} (${f.before} → ${f.openings})`).join(", ")}.</> : null}
            </p>
          ) : (
            <p className="m-0 text-xs text-muted">No skill area moved enough to call it a trend ({kind === "daily" ? "5" : "10"}+ openings needed).</p>
          )}
        </div>
        <div className="flex flex-col gap-2">
          <h3 className="m-0 text-sm font-semibold">Companies hiring most</h3>
          <Table
            head={["Company", "Openings", "India possible"]}
            rows={m.companies.map((c) => [
              <span key="c">{c.company}{c.new ? <span className="ml-1.5 px-1.5 py-0.5 rounded bg-[#E7F6EC] text-[#11692F] text-[11px] font-semibold">new</span> : null}</span>,
              num(c.openings),
              num(c.fits),
            ])}
          />
        </div>
      </div>
      <p className="m-0 text-xs text-muted">
        Countries: {m.countries.map((c) => `${c.country === "unknown" ? "not given" : c.country} ${c.openings}`).join(" · ") || "—"}
        {engTotal ? <> · Type: {eng.map(([k, v]) => `${k.replace(/_/g, " ")} ${Math.round((100 * v) / engTotal)}%`).join(", ")} (known for {m.engagement_known_pct ?? 0}%)</> : null}
      </p>
    </Section>
  );
}

function Offshore({ o }: { o: ReportOffshore }) {
  const ask = o.ask_companies[0];
  return (
    <Section
      title="2. Offshore: what can be done from India"
      headline={<>{num(o.fits)} openings are Eligible or Likely ({o.fit_rate_pct ?? 0}%). {num(o.unclear)} are unclear: a question to the company can open them.</>}
      todo={ask ? `Ask ${ask.company} whether India is possible: ${ask.unclear_openings} of their openings wait on that answer ("Ask the company" on the opportunity).` : undefined}
    >
      <div className="flex flex-wrap gap-2">
        {o.classes.map((c) => (
          <span key={c.label} className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-canvas text-sm">
            {c.label === "unassessed" ? "Not assessed yet" : c.label} <span className="font-semibold tabular-nums">{num(c.openings)}</span>
            <Delta pct={c.change_pct} now={c.openings} before={c.before} />
          </span>
        ))}
      </div>
      <div className="grid gap-4 md:grid-cols-3">
        <div className="flex flex-col gap-2">
          <h3 className="m-0 text-sm font-semibold">What blocks India</h3>
          <Table head={["Reason", "Jobs"]} rows={o.blockers.map((b) => [b.reason, num(b.jobs)])} />
        </div>
        <div className="flex flex-col gap-2">
          <h3 className="m-0 text-sm font-semibold">Most asked question</h3>
          <Table head={["Question", "Jobs"]} rows={o.questions.map((q) => [q.question, num(q.jobs)])} />
        </div>
        <div className="flex flex-col gap-2">
          <h3 className="m-0 text-sm font-semibold">Companies worth asking</h3>
          <Table head={["Company", "Unclear"]} rows={o.ask_companies.map((c) => [c.company, num(c.unclear_openings)])} />
        </div>
      </div>
    </Section>
  );
}

function Sales({ s }: { s: ReportSales }) {
  const best = (s.reply_by_score ?? []).filter((b) => b.reply_rate_pct != null).sort((a, b) => (b.reply_rate_pct ?? 0) - (a.reply_rate_pct ?? 0))[0];
  return (
    <Section
      title="3. Sales: how our work is going"
      headline={
        <>
          {num(s.new_opportunities)} new opportunities ({num(s.new_prioritized)} prioritized) <Delta pct={s.new_opportunities_before ? (100 * (s.new_opportunities - s.new_opportunities_before)) / s.new_opportunities_before : null} now={s.new_opportunities} before={s.new_opportunities_before} />
          <span className="text-muted"> · {num(s.steps_total)} sales steps recorded (before: {num(s.steps_total_before)})</span>
        </>
      }
      todo={s.stuck ? `${plural(s.stuck, "opportunity was", "opportunities were")} contacted 14+ days ago with no update since: follow up or close ${s.stuck === 1 ? "it" : "them"}.` : undefined}
    >
      <div className="flex flex-wrap gap-2">
        {s.steps.length ? (
          s.steps.map((st) => (
            <span key={st.stage} className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-canvas text-sm">
              <span className="capitalize">{st.stage}</span> <span className="font-semibold tabular-nums">{st.count}</span>
              <span className="text-xs text-muted">(before {st.before})</span>
            </span>
          ))
        ) : (
          <span className="text-sm text-muted">No sales steps recorded in this time. Steps are added on the Opportunities page.</span>
        )}
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="flex flex-col gap-2">
          <h3 className="m-0 text-sm font-semibold">Best new opportunities</h3>
          <Table
            head={["Company", "Skill area", "Score"]}
            rows={s.top_new.map((t) => [<Link key="l" to={`/opportunities?company=${encodeURIComponent(t.company)}`} className="text-brand">{t.company}</Link>, family(t.role_family), t.score.toFixed(0)])}
          />
        </div>
        {s.stuck_top ? (
          <div className="flex flex-col gap-2">
            <h3 className="m-0 text-sm font-semibold">Waiting after “contacted”</h3>
            <Table head={["Company", "Skill area", "Days"]} rows={s.stuck_top.map((t) => [<Link key="l" to={`/opportunities?company=${encodeURIComponent(t.company)}`} className="text-brand">{t.company}</Link>, family(t.role_family), num(t.days)])} />
          </div>
        ) : null}
      </div>
      {s.reply_by_score ? (
        <div className="flex flex-col gap-2">
          <h3 className="m-0 text-sm font-semibold">Does the score pick the right companies? (reply rate, last 90 days)</h3>
          <Table
            head={["Score when contacted", "Contacted", "Replied", "Reply rate"]}
            rows={s.reply_by_score.map((b) => [b.band, num(b.contacted), num(b.replied), b.reply_rate_pct == null ? "too few" : `${b.reply_rate_pct}%`])}
          />
          <p className="m-0 text-xs text-muted">
            {best ? `Highest reply rate: score ${best.band}. ` : ""}Higher scores should get more replies; if they do not, the weights need a look (Agent 4 tuning).
          </p>
        </div>
      ) : null}
    </Section>
  );
}

function Forecast({ f }: { f: ReportForecast }) {
  const o = f.offers;
  return (
    <Section
      title="4. What is coming: forecast"
      headline={
        o && !o.error && o.target != null ? (
          <>This month: {num(o.achieved)} offers so far, about {o.forecast} expected, target {o.target}{o.gap ? <> · short by {o.gap}: about {o.openings_needed} more confirmed openings needed</> : " · on track"}.</>
        ) : undefined
      }
      todo={o?.recommendations?.[0]}
    >
      <p className="m-0 text-sm text-muted">{f.note ?? "Forecast not built yet."}</p>
      {f.status === "live" && f.families.length ? (
        <Table head={["Skill area", "Next weeks"]} rows={f.families.map((x) => [family(String(x.role_family ?? "")), String(x.total ?? x.weekly ?? "—")])} />
      ) : null}
      {o?.note ? <p className="m-0 text-xs text-muted">{o.note}</p> : null}
    </Section>
  );
}

function Quality({ q, onTab }: { q: ReportQuality; onTab: (t: TabKey) => void }) {
  const d = q.descriptions;
  const a2 = q.agent2 ?? {};
  return (
    <Section
      title="5. Data quality: can we trust these numbers"
      headline={q.gates ? <>{q.passed} of {(q.passed ?? 0) + (q.failed ?? 0)} measured gates pass{q.failed ? `, ${q.failed} fail` : ""}{q.needs_labels ? ` · ${q.needs_labels} wait for team labels` : ""}.</> : "Quality gates not measured yet."}
    >
      {q.gates ? (
        <div className="flex flex-wrap gap-2">
          {q.gates.filter((g) => g.status !== "needs_labels").map((g) => (
            <span key={g.title} className={`px-2.5 py-1 rounded-lg text-xs font-semibold ${g.status === "pass" ? "bg-[#E7F6EC] text-[#11692F]" : g.status === "fail" ? "bg-[#FEF3F2] text-[#B42318]" : "bg-canvas text-body"}`}>
              {g.status === "pass" ? "✓" : g.status === "fail" ? "✕" : "i"} {g.title}
              {g.value != null ? ` ${g.value}${g.unit === "%" ? "%" : ""}` : ""}
            </span>
          ))}
        </div>
      ) : null}
      <div className="grid gap-4 md:grid-cols-2">
        <div className="flex flex-col gap-2">
          <h3 className="m-0 text-sm font-semibold">Jobs without a description</h3>
          {d && !isError(d) ? (
            <>
              <p className="m-0 text-sm">{num(d.missing)} of {num(d.jobs)} live jobs ({d.missing_pct ?? 0}%)</p>
              <Table head={["Source", "Missing", "Of"]} rows={d.sources.map((s) => [s.source, `${num(s.missing)} (${s.pct}%)`, num(s.of)])} />
            </>
          ) : (
            <p className="m-0 text-sm text-muted">Not measured.</p>
          )}
        </div>
        <div className="flex flex-col gap-2">
          <h3 className="m-0 text-sm font-semibold">Sources with problems</h3>
          <Table head={["Source", "Problem"]} rows={(q.source_problems ?? []).map((p) => [p.source, <span key="m" className={p.level === "critical" ? "text-[#B42318]" : ""}>{p.message || p.level}</span>])} />
        </div>
      </div>
      <p className="m-0 text-sm">
        Job Intelligence (how well job posts are read):{" "}
        {q.agent2 ? (
          <>
            remote / on-site read right {a2.work_model ?? "—"}%, contract / full-time read right {a2.engagement ?? "—"}%.{" "}
          </>
        ) : (
          "not checked yet. "
        )}
        <button type="button" onClick={() => onTab("developer")} className="text-brand bg-transparent border-0 p-0 cursor-pointer underline">Job Intelligence report</button>
        {" · "}
        <button type="button" onClick={() => onTab("scorecard")} className="text-brand bg-transparent border-0 p-0 cursor-pointer underline">Full scorecard</button>
      </p>
    </Section>
  );
}

// ---------------------------------------------------------------- one report

function ReportView({ r, onTab }: { r: AnalysisReport; onTab: (t: TabKey) => void }) {
  const m = isError(r.market) ? null : r.market;
  const o = isError(r.offshore) ? null : r.offshore;
  const s = isError(r.sales) ? null : r.sales;
  const q = r.quality && !isError(r.quality) ? r.quality : null;
  return (
    <div className="flex flex-col gap-4">
      {r.highlights.length ? (
        <Card className="flex flex-col gap-1.5">
          <SectionTitle>Summary {r.kind === "daily" ? "of the last 24 hours" : "of the last 7 days"}</SectionTitle>
          <ul className="m-0 pl-5 flex flex-col gap-1 text-[15px]">
            {r.highlights.map((h) => <li key={h}>{h}</li>)}
          </ul>
        </Card>
      ) : null}
      {r.attention.length ? (
        <p role="alert" className="m-0 px-4 py-3 rounded-lg bg-[#FEF3F2] text-[#B42318] text-sm">
          <span className="font-semibold">Needs attention: </span>
          {r.attention.join(" · ")}
        </p>
      ) : null}
      <div className="grid gap-3 grid-cols-2 lg:grid-cols-5">
        <Stat label="New unique openings" value={num(m?.openings)} delta={m?.compared === false ? <NoBase /> : <Delta pct={m?.change_pct} now={m?.openings} before={m?.openings_before} />} />
        <Stat label="India possible (Eligible + Likely)" value={num(o?.fits)} delta={m?.compared === false ? <NoBase /> : <Delta pct={m?.fits_change_pct} now={m?.fits} before={m?.fits_before} />} sub={o?.fit_rate_pct != null ? `${o.fit_rate_pct}%` : undefined} />
        <Stat label="New opportunities" value={num(s?.new_opportunities)} sub={s ? `${s.new_prioritized} prioritized` : undefined} />
        <Stat label="Sales steps" value={num(s?.steps_total)} sub={s ? `before ${s.steps_total_before}` : undefined} />
        {r.kind === "weekly" ? (
          <Stat label="Quality gates" value={q?.gates ? `${q.passed}/${(q.passed ?? 0) + (q.failed ?? 0)}` : "—"} sub="pass" />
        ) : (
          <Stat label="Needs attention" value={r.attention.length} sub={r.attention.length ? "see above" : "all quiet"} />
        )}
      </div>
      {m ? <Market m={m} kind={r.kind} /> : <Card><Failed s={r.market as SectionError} /></Card>}
      {o ? <Offshore o={o} /> : null}
      {s ? <Sales s={s} /> : <Card><Failed s={r.sales as SectionError} /></Card>}
      {r.forecast ? (isError(r.forecast) ? <Card><Failed s={r.forecast} /></Card> : <Forecast f={r.forecast} />) : null}
      {r.quality ? (isError(r.quality) ? <Card><Failed s={r.quality} /></Card> : <Quality q={r.quality} onTab={onTab} />) : null}
    </div>
  );
}

function ReportTab({ kind, onTab }: { kind: ReportKind; onTab: (t: TabKey) => void }) {
  const qc = useQueryClient();
  const [id, setId] = useState<string | undefined>(undefined); // undefined = live
  const [now, setNow] = useState(() => Date.now());
  const q = useQuery({
    queryKey: ["report", kind, id ?? "live"],
    queryFn: () => fetchReport(kind, id),
    refetchInterval: id ? false : 5 * 60_000, // live: a fresh copy every 5 minutes while the page is open
    refetchOnWindowFocus: !id,
  });
  const refresh = useMutation({
    mutationFn: () => fetchReport(kind, undefined, true),
    onSuccess: (data) => qc.setQueryData(["report", kind, "live"], data),
  });
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(t);
  }, []);
  const r = q.data?.report;
  const history = q.data?.history ?? [];
  const live = !id;
  const span = (a: string, b: string) => (kind === "daily" && a.length <= 10 ? day(a) : `${when(a)} – ${when(b)}`);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-col gap-0.5">
          {r ? (
            live ? (
              <>
                <p className="m-0 text-sm font-semibold">
                  {kind === "daily" ? "Last 24 hours" : "Last 7 days"}
                  <span className="font-normal text-muted"> compared with {kind === "daily" ? "the same 24 hours last week" : "the 7 days before"}</span>
                </p>
                <p className="m-0 text-xs text-muted">
                  <span aria-hidden="true" className="inline-block w-2 h-2 rounded-full bg-[#12B76A] mr-1.5 align-middle" />
                  Live · updated {minutesAgo(r.at, now)} · new data comes in as the agents find it
                </p>
              </>
            ) : (
              <>
                <p className="m-0 text-sm font-semibold">
                  Saved copy: {span(r.period.start, r.period.end)}
                  <span className="font-normal text-muted"> compared with {span(r.period.prev_start, r.period.prev_end)}</span>
                </p>
                <p className="m-0 text-xs text-muted">Saved {formatDateTime(r.at)} · <button type="button" onClick={() => setId(undefined)} className="text-brand bg-transparent border-0 p-0 cursor-pointer underline">Back to live</button></p>
              </>
            )
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {history.length ? (
            <label className="text-sm text-muted flex items-center gap-2">
              Show
              <select
                value={id ?? ""}
                onChange={(e) => setId(e.target.value || undefined)}
                className="min-h-11 px-2 rounded-lg border border-line bg-white text-sm text-body"
              >
                <option value="">Live (now)</option>
                {history.map((h) => (
                  <option key={h.id} value={h.id}>Saved {h.at ? formatDateTime(h.at) : span(h.start, h.end)}</option>
                ))}
              </select>
            </label>
          ) : null}
          {live ? (
            <button
              type="button"
              onClick={() => refresh.mutate()}
              disabled={refresh.isPending}
              className="min-h-11 px-4 rounded-lg bg-brand text-white text-sm font-semibold border-0 cursor-pointer hover:bg-brand-dark disabled:opacity-60 disabled:cursor-not-allowed"
            >
              {refresh.isPending ? "Updating…" : "Update now"}
            </button>
          ) : null}
        </div>
      </div>
      {refresh.isError ? <ErrorBox error={refresh.error} /> : null}
      {q.isError ? <ErrorBox error={q.error} /> : null}
      {q.isLoading ? <Loading /> : null}
      {r ? <ReportView r={r} onTab={onTab} /> : null}
      {r && live ? (
        <p className="m-0 text-xs text-muted">
          A copy is also saved {kind === "daily" ? "every morning at 9" : "every Friday at 6 pm"} (India time), so you can look back with “Show”.
        </p>
      ) : null}
    </div>
  );
}

export default function Reports() {
  const [params, setParams] = useSearchParams();
  const tab = (TABS.find((t) => t.key === params.get("tab"))?.key ?? "weekly") as TabKey;
  const setTab = (t: TabKey) => {
    setParams({ tab: t }, { replace: true });
    window.scrollTo({ top: 0 });
  };
  return (
    <>
      <PageHeader title="Reports" subtitle={TABS.find((t) => t.key === tab)?.hint} />
      <div role="tablist" aria-label="Reports" className="flex flex-wrap gap-1 border-b border-line">
        {TABS.map((t) => (
          <button
            key={t.key}
            role="tab"
            type="button"
            aria-selected={tab === t.key}
            onClick={() => setTab(t.key)}
            className={`min-h-11 px-4 -mb-px border-0 border-b-2 bg-transparent text-sm cursor-pointer ${tab === t.key ? "border-brand text-brand font-semibold" : "border-transparent text-body hover:text-brand"}`}
          >
            {t.label}
          </button>
        ))}
      </div>
      {tab === "daily" ? <ReportTab key="daily" kind="daily" onTab={setTab} /> : null}
      {tab === "weekly" ? <ReportTab key="weekly" kind="weekly" onTab={setTab} /> : null}
      {tab === "scorecard" ? <QualityGates embedded /> : null}
      {tab === "developer" ? <IntelReports embedded /> : null}
    </>
  );
}
