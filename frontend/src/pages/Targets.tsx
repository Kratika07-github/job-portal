import { Fragment, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { fetchTargetContacts, fetchTargetSummary, fetchTargets, type Target } from "../api";
import { ContactList } from "../components/ContactVendor";
import { Card, ErrorBox, Loading, PageHeader, SourceBadge } from "../components/ui";
import { formatDate, formatDateTime } from "../lib/format";

const PRIORITIES = ["", "P1", "P2", "P3"];
const MATCHES = [
  { value: "", label: "All" },
  { value: "matched", label: "Board found" },
  { value: "possible", label: "Needs check" },
  { value: "none", label: "No board" },
];

const MATCH_LABEL: Record<Target["ats_match"], string> = {
  confirmed: "Confirmed",
  likely: "Likely",
  possible: "Check",
  none: "",
};

function MiniStat({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs text-muted font-medium">{label}</span>
      <span className="font-display text-2xl font-semibold">{value}</span>
    </div>
  );
}

function PriorityPill({ priority }: { priority: string | null }) {
  if (!priority) return <span className="text-muted">—</span>;
  const tone =
    priority === "P1" ? "bg-[#E7F6EC] text-[#11692F]" : priority === "P2" ? "bg-brand-soft text-brand-dark" : "bg-[#F2F4F7] text-body";
  return <span className={`inline-block px-2 py-0.5 rounded-full text-xs font-semibold ${tone}`}>{priority}</span>;
}

function AtsCell({ t }: { t: Target }) {
  if (t.ats_match === "none" || !t.ats_provider)
    return (
      <div className="flex flex-col gap-0.5">
        <span className="text-muted text-xs">No board found</span>
        {t.career_ats ? (
          <span className="text-xs text-body" title={t.career_page ?? undefined}>
            Careers site uses: <span className="font-semibold">{t.career_ats}</span>
          </span>
        ) : null}
      </div>
    );
  return (
    <div className="flex flex-col gap-1 items-start">
      <div className="flex items-center gap-1.5">
        <SourceBadge source={t.ats_provider} />
        <span
          title={t.ats_note ?? undefined}
          className={`text-xs font-semibold ${t.ats_match === "possible" ? "text-[#9A3412]" : "text-muted"}`}
        >
          {MATCH_LABEL[t.ats_match]}
        </span>
      </div>
      <span className="text-xs text-muted">{t.ats_slug}</span>
    </div>
  );
}

export default function Targets() {
  const [params, setParams] = useSearchParams();
  const [openContacts, setOpenContacts] = useState<number | null>(null);
  const q = params.get("q") ?? "";
  const companyType = params.get("type") ?? "";
  const priority = params.get("priority") ?? "";
  const match = params.get("match") ?? "";
  const hiring = params.get("hiring") === "1";
  const [qInput, setQInput] = useState(q);

  const update = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    setParams(next, { replace: true });
  };

  useEffect(() => {
    const t = setTimeout(() => {
      if (qInput !== q) update({ q: qInput.trim() });
    }, 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qInput]);

  const summary = useQuery({ queryKey: ["target-summary"], queryFn: fetchTargetSummary });
  const targets = useQuery({
    queryKey: ["targets", { q, companyType, priority, match, hiring }],
    queryFn: () => fetchTargets({ q, companyType, priority, match, hiring }),
    placeholderData: keepPreviousData,
  });
  const s = summary.data;
  const boardsFound = s ? s.total - (s.by_match.none ?? 0) : 0;

  return (
    <>
      <PageHeader
        title="Targets"
        subtitle={
          s?.matched_at
            ? `Ziventra target companies, matched to ATS boards and jobs · updated ${formatDateTime(s.matched_at)}`
            : "Ziventra target companies. Run: python -m app.targets.match"
        }
      />

      {summary.isError ? <ErrorBox error={summary.error} /> : null}
      {s ? (
        <Card>
          <div className="grid grid-cols-[repeat(auto-fit,minmax(140px,1fr))] gap-4">
            <MiniStat label="Target companies" value={s.total} />
            <MiniStat label="ATS board found" value={boardsFound} />
            <MiniStat label="Needs check" value={s.by_match.possible ?? 0} />
            <MiniStat label="Hiring (last 7 days)" value={s.hiring_7d} />
            <MiniStat label="Jobs (last 7 days)" value={s.jobs_7d.toLocaleString()} />
          </div>
        </Card>
      ) : null}

      <section aria-label="Filters" className="bg-white border border-line rounded-xl p-4 flex flex-wrap items-end gap-4">
        <div className="flex-[2_1_220px] flex flex-col gap-1.5">
          <label htmlFor="tq" className="text-[13px] font-medium text-body">Search company</label>
          <input
            id="tq"
            type="search"
            value={qInput}
            onChange={(e) => setQInput(e.target.value)}
            placeholder="e.g. Databricks, Collabera"
            className="min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white"
          />
        </div>
        <div className="flex-[1_1_180px] flex flex-col gap-1.5">
          <label htmlFor="ttype" className="text-[13px] font-medium text-body">Company type</label>
          <select
            id="ttype"
            value={companyType}
            onChange={(e) => update({ type: e.target.value })}
            className="min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white"
          >
            <option value="">All types</option>
            {Object.keys(s?.by_type ?? {})
              .sort()
              .map((t) => (
                <option key={t} value={t}>
                  {t} ({s?.by_type[t]})
                </option>
              ))}
          </select>
        </div>
        <fieldset className="flex flex-col gap-1.5 border-0 p-0 m-0">
          <legend className="text-[13px] font-medium text-body mb-1.5">Priority</legend>
          <div className="flex gap-1.5">
            {PRIORITIES.map((p) => (
              <button
                key={p || "all"}
                type="button"
                aria-pressed={priority === p}
                onClick={() => update({ priority: p })}
                className={`min-h-11 px-3.5 rounded-lg text-sm font-semibold border ${
                  priority === p ? "bg-brand text-white border-brand" : "bg-white text-body border-[#D0D5DD] hover:bg-canvas"
                }`}
              >
                {p || "All"}
              </button>
            ))}
          </div>
        </fieldset>
        <div className="flex-[1_1_160px] flex flex-col gap-1.5">
          <label htmlFor="tmatch" className="text-[13px] font-medium text-body">ATS board</label>
          <select
            id="tmatch"
            value={match}
            onChange={(e) => update({ match: e.target.value })}
            className="min-h-11 box-border px-3 border border-[#D0D5DD] rounded-lg text-sm bg-white"
          >
            {MATCHES.map((m) => (
              <option key={m.value} value={m.value}>
                {m.label}
              </option>
            ))}
          </select>
        </div>
        <label className="min-h-11 flex items-center gap-2 text-sm font-medium text-body cursor-pointer">
          <input type="checkbox" checked={hiring} onChange={(e) => update({ hiring: e.target.checked ? "1" : "" })} className="w-4 h-4" />
          Hiring in last 7 days
        </label>
      </section>

      {targets.isError ? <ErrorBox error={targets.error} /> : null}
      {targets.isLoading ? <Loading /> : null}
      {targets.data && targets.data.length === 0 ? (
        <p className="m-0 text-sm text-muted">No target companies match these filters.</p>
      ) : null}

      {targets.data && targets.data.length > 0 ? (
        <Card className="p-0 overflow-hidden">
          <p className="m-0 px-5 pt-4 text-xs text-muted">
            {targets.data.length} companies · jobs counted by posting date · "Check" means the board match is uncertain
          </p>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1000px] border-collapse text-sm">
              <thead>
                <tr className="text-left text-muted text-xs uppercase tracking-wide">
                  <th scope="col" className="px-5 py-2.5 font-semibold">Company</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Priority</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">ATS</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold text-right">2 days</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold text-right">7 days</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold text-right">All</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Contacts</th>
                  <th scope="col" className="pl-3 pr-5 py-2.5 font-semibold">Top roles</th>
                </tr>
              </thead>
              <tbody>
                {targets.data.map((t) => (
                  <Fragment key={t.id}>
                  <tr className="border-t border-line-soft align-top">
                    <td className="px-5 py-3">
                      <div className="font-semibold">{t.name}</div>
                      <div className="text-xs text-muted">
                        {t.company_type ?? "—"}
                        {t.website ? (
                          <>
                            {" · "}
                            <a href={t.website} target="_blank" rel="noreferrer" className="text-brand">
                              website
                            </a>
                          </>
                        ) : null}
                      </div>
                    </td>
                    <td className="px-3 py-3"><PriorityPill priority={t.priority} /></td>
                    <td className="px-3 py-3"><AtsCell t={t} /></td>
                    <td className="px-3 py-3 text-right tabular-nums">{t.jobs_2d || "—"}</td>
                    <td className="px-3 py-3 text-right tabular-nums font-semibold">{t.jobs_7d || "—"}</td>
                    <td className="px-3 py-3 text-right tabular-nums">
                      {t.jobs_total ? (
                        <Link to={`/jobs?q=${encodeURIComponent(t.board_company || t.name)}`} className="text-brand font-semibold">
                          {t.jobs_total}
                        </Link>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="px-3 py-3">
                      {t.contacts ? (
                        <button
                          type="button"
                          aria-expanded={openContacts === t.id}
                          onClick={() => setOpenContacts(openContacts === t.id ? null : t.id)}
                          className="text-brand font-semibold text-sm whitespace-nowrap"
                        >
                          {t.contacts} contact{t.contacts > 1 ? "s" : ""} {openContacts === t.id ? "▴" : "▾"}
                        </button>
                      ) : (
                        <span className="text-muted">—</span>
                      )}
                    </td>
                    <td className="pl-3 pr-5 py-3 text-xs text-body max-w-[300px]">
                      {t.top_titles ?? <span className="text-muted">—</span>}
                      {t.last_posted_at ? <div className="text-muted mt-1">Latest {formatDate(t.last_posted_at)}</div> : null}
                    </td>
                  </tr>
                  {openContacts === t.id ? (
                    <tr className="bg-[#FAFBFF]">
                      <td colSpan={8} className="px-5 py-3">
                        <TargetContacts id={t.id} />
                      </td>
                    </tr>
                  ) : null}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      ) : null}
    </>
  );
}

/** Everyone in the contact sheet for one target, best first (work email, then personal, then LinkedIn). */
function TargetContacts({ id }: { id: number }) {
  const q = useQuery({ queryKey: ["target-contacts", id], queryFn: () => fetchTargetContacts(id), staleTime: 5 * 60_000 });
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorBox error={q.error} />;
  if (!q.data || q.data.length === 0) return <p className="m-0 text-sm text-muted">No contacts.</p>;
  return (
    <div className="max-h-[420px] overflow-auto">
      <ContactList contacts={q.data} />
    </div>
  );
}
