import { useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  fetchCompanyAliases,
  fetchCompanySuggestions,
  mergeCompanies,
  previewCompanyMerge,
  scanCompanies,
  searchCompanies,
  separateCompanies,
  type CompanySuggestion,
} from "../api";
import { Card, ErrorBox, Loading, PageHeader, SectionTitle } from "../components/ui";
import { formatDate } from "../lib/format";
import { familyLabel } from "../lib/labels";

// One company under different names (plan 1.3, entity resolution). Writing differences (Ltd, .com, &, accents) are
// joined by themselves; descriptor words (Digital, Solutions ...) only with proof (same website or ATS board);
// everything else is a suggestion a person decides here.

const HOW: Record<string, string> = {
  admin: "By an admin",
  "auto:domain": "Automatic: same company website",
  "auto:board": "Automatic: same ATS board",
};
const WHY: Record<string, string> = {
  "same name apart from a descriptor word": "Same name apart from a word like Digital / Solutions (no proof yet)",
  "one name starts the other": "One name starts the other (could be a division)",
  acronym: "Acronym",
};
const btn = "min-h-9 px-3 rounded-lg text-sm font-semibold border disabled:opacity-50";

function Evidence({ ev }: { ev: { domains?: string[]; boards?: string[] } }) {
  const parts = [...(ev.domains ?? []).map((d) => `website ${d}`), ...(ev.boards ?? []).map((b) => `board ${b}`)];
  return parts.length ? <span className="text-xs text-muted">{parts.join(", ")}</span> : null;
}

export default function Companies() {
  const qc = useQueryClient();
  const sug = useQuery({ queryKey: ["company-suggestions"], queryFn: fetchCompanySuggestions });
  const al = useQuery({ queryKey: ["company-aliases"], queryFn: fetchCompanyAliases });
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["company-suggestions"] });
    qc.invalidateQueries({ queryKey: ["company-aliases"] });
    qc.invalidateQueries({ queryKey: ["opportunities"] });
    qc.invalidateQueries({ queryKey: ["command-center"] });
  };
  const scan = useMutation({ mutationFn: scanCompanies, onSuccess: refresh });
  // "Same company" / "Join" first shows what would move; the join happens only after "Yes, join them"
  const [pending, setPending] = useState<{ from: string; to: string } | null>(null);
  const merge = useMutation({
    mutationFn: ({ from, to }: { from: string; to: string }) => mergeCompanies(from, to),
    onSuccess: () => {
      setPending(null);
      refresh();
    },
  });
  const sep = useMutation({ mutationFn: ({ key, other }: { key: string; other: string | null }) => separateCompanies(key, other), onSuccess: refresh });
  const err = merge.error ?? sep.error ?? scan.error;

  // keep the name with more jobs (an acronym goes into the full name)
  const into = (s: CompanySuggestion) => (s.why === "acronym" ? { from: s.a, to: s.b } : s.a_jobs > s.b_jobs ? { from: s.b, to: s.a } : { from: s.a, to: s.b });

  return (
    <>
      <PageHeader
        title="Company records"
        subtitle="One company written different ways counts as one: its openings, opportunities, requirements, sales steps and answers."
        action={
          <button type="button" disabled={scan.isPending} onClick={() => scan.mutate()} className={`${btn} min-h-10 bg-white border-line-strong`}>
            {scan.isPending ? "Scanning…" : "Scan now"}
          </button>
        }
      />
      <ManualMerge
        onAsk={setPending}
        footer={
          <>
            <p className="m-0 text-xs text-muted" title="Joined by themselves: only the writing differs (Ltd / Limited / Inc / LLP, .com, & or and, The, accents). Joined with proof: names that differ only by a word like Digital, Solutions or Services and share the company website or ATS board. Everything else you decide here; similar names are never joined on a guess. The check runs every day after a fetch.">
              <span className="font-semibold text-body">How names join:</span> by themselves when only the writing differs, with proof when the website or ATS board matches; anything else you decide here.
            </p>
            {scan.data ? (
              <p role="status" className="m-0 text-xs text-success">
                Checked {scan.data.scan.companies.toLocaleString()} companies: {scan.data.scan.auto_merged} joined with proof,{" "}
                {scan.data.scan.suggestions} to decide.
              </p>
            ) : null}
            {err ? (
              <p role="alert" className="m-0 text-xs text-danger">
                {err instanceof Error ? err.message : String(err)}
              </p>
            ) : null}
          </>
        }
      />

      {pending ? (
        <ConfirmMerge
          pending={pending}
          busy={merge.isPending}
          onYes={() => merge.mutate(pending)}
          onNo={() => setPending(null)}
        />
      ) : null}

      <Card className="flex flex-col gap-3">
        <SectionTitle>Might be the same company</SectionTitle>
        {sug.isLoading ? <Loading /> : null}
        {sug.isError ? <ErrorBox error={sug.error} /> : null}
        {sug.data && sug.data.length === 0 ? <p className="m-0 text-sm text-muted">Nothing to decide. Run “Scan now” after a fetch.</p> : null}
        {sug.data && sug.data.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[820px] border-collapse text-sm">
              <thead>
                <tr className="text-left text-muted text-xs uppercase tracking-wide">
                  <th scope="col" className="py-2 pr-2 font-semibold">Name</th>
                  <th scope="col" className="p-2 font-semibold">Name</th>
                  <th scope="col" className="p-2 font-semibold">Why</th>
                  <th scope="col" className="py-2 pl-2 font-semibold">Decide</th>
                </tr>
              </thead>
              <tbody>
                {sug.data.map((s) => {
                  const m = into(s);
                  return (
                    <tr key={s.id} className="border-t border-line-soft align-top">
                      <td className="py-2 pr-2">
                        <span className="font-semibold">{s.a_name}</span> <span className="text-xs text-muted">{s.a_jobs} jobs</span>
                      </td>
                      <td className="p-2">
                        <span className="font-semibold">{s.b_name}</span> <span className="text-xs text-muted">{s.b_jobs} jobs</span>
                      </td>
                      <td className="p-2">
                        {WHY[s.why] ?? s.why} <Evidence ev={s.evidence} />
                      </td>
                      <td className="py-2 pl-2 whitespace-nowrap">
                        <div className="flex gap-2">
                          <button
                            type="button"
                            disabled={merge.isPending}
                            onClick={() => setPending(m)}
                            className={`${btn} bg-brand text-white border-brand`}
                            title={`Keep the history under ${m.to === s.a ? s.a_name : s.b_name}`}
                          >
                            Same company
                          </button>
                          <button
                            type="button"
                            disabled={sep.isPending}
                            onClick={() => sep.mutate({ key: s.a, other: s.b })}
                            className={`${btn} bg-white border-line-strong text-body`}
                          >
                            Different
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : null}
      </Card>

      <Card className="flex flex-col gap-3">
        <SectionTitle>Joined names</SectionTitle>
        {al.isLoading ? <Loading /> : null}
        {al.data && al.data.length === 0 ? <p className="m-0 text-sm text-muted">No names joined yet.</p> : null}
        {al.data && al.data.length > 0 ? (
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="text-left text-muted text-xs uppercase tracking-wide">
                <th scope="col" className="py-2 pr-2 font-semibold">Name</th>
                <th scope="col" className="p-2 font-semibold">Counted as</th>
                <th scope="col" className="p-2 font-semibold">How</th>
                <th scope="col" className="p-2 font-semibold">When</th>
                <th scope="col" className="py-2 pl-2 font-semibold" />
              </tr>
            </thead>
            <tbody>
              {al.data.map((a) => (
                <tr key={a.key} className="border-t border-line-soft align-top">
                  <td className="py-2 pr-2">{a.key}</td>
                  <td className="p-2 font-semibold">{a.to_name}</td>
                  <td className="p-2">
                    {HOW[a.how] ?? a.how} <Evidence ev={a.evidence} />
                  </td>
                  <td className="p-2 whitespace-nowrap">{formatDate(a.at)}</td>
                  <td className="py-2 pl-2">
                    <button
                      type="button"
                      disabled={sep.isPending}
                      onClick={() => {
                        if (window.confirm(`Treat "${a.key}" as a different company from now on? Records already joined stay joined.`))
                          sep.mutate({ key: a.key, other: a.to });
                      }}
                      className={`${btn} bg-white border-danger-line text-danger`}
                    >
                      Separate
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </Card>
    </>
  );
}

function ManualMerge({ onAsk, footer }: { onAsk: (p: { from: string; to: string }) => void; footer?: ReactNode }) {
  const [qa, setQa] = useState("");
  const [qb, setQb] = useState("");
  const [a, setA] = useState<{ key: string; name: string } | null>(null);
  const [b, setB] = useState<{ key: string; name: string } | null>(null);
  const ra = useQuery({ queryKey: ["company-search", qa], queryFn: () => searchCompanies(qa), enabled: qa.trim().length >= 2 && !a });
  const rb = useQuery({ queryKey: ["company-search", qb], queryFn: () => searchCompanies(qb), enabled: qb.trim().length >= 2 && !b });
  const ask = () => {
    onAsk({ from: a!.key, to: b!.key });
    setA(null);
    setB(null);
    setQa("");
    setQb("");
  };
  const pick = (
    label: string,
    q: string,
    setQ: (v: string) => void,
    sel: { key: string; name: string } | null,
    setSel: (v: { key: string; name: string } | null) => void,
    res: { key: string; name: string }[] | undefined,
  ) => (
    <div className="flex-[1_1_260px] flex flex-col gap-1.5 text-sm">
      <span className="text-[13px] font-medium text-body">{label}</span>
      {sel ? (
        <span className="flex items-center gap-2">
          <span className="font-semibold">{sel.name}</span>
          <button type="button" onClick={() => setSel(null)} className="text-brand bg-transparent border-0 p-0 cursor-pointer text-xs">
            change
          </button>
        </span>
      ) : (
        <>
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Type a company name"
            aria-label={label}
            className="min-h-10 box-border px-3 border border-line rounded-xl text-sm bg-white focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20"
          />
          {(res ?? []).length ? (
            <ul className="m-0 p-0 list-none border border-line rounded-lg max-h-40 overflow-auto">
              {(res ?? []).map((r) => (
                <li key={r.key}>
                  <button type="button" onClick={() => setSel(r)} className="w-full text-left px-3 py-1.5 bg-white border-0 hover:bg-canvas cursor-pointer">
                    {r.name}
                  </button>
                </li>
              ))}
            </ul>
          ) : null}
        </>
      )}
    </div>
  );
  return (
    <Card className="flex flex-col gap-3">
      <SectionTitle>Join two names by hand</SectionTitle>
      <p className="m-0 text-xs text-muted">For a parent and its unit you sell to as one account, or an acronym we did not catch. The history moves to the second name.</p>
      <div className="flex flex-wrap items-end gap-4">
        {pick("This name…", qa, setQa, a, setA, ra.data)}
        {pick("…is the same company as", qb, setQb, b, setB, rb.data)}
        <button
          type="button"
          disabled={!a || !b || a.key === b.key}
          onClick={ask}
          className={`${btn} min-h-10 bg-brand text-white border-brand`}
        >
          Join
        </button>
      </div>
      {footer ? <div className="flex flex-col gap-1 pt-3 border-t border-line-soft">{footer}</div> : null}
    </Card>
  );
}

/** The confirm step: what joining two names moves, before anything changes. */
function ConfirmMerge({
  pending,
  busy,
  onYes,
  onNo,
}: {
  pending: { from: string; to: string };
  busy: boolean;
  onYes: () => void;
  onNo: () => void;
}) {
  const q = useQuery({
    queryKey: ["company-merge-preview", pending],
    queryFn: () => previewCompanyMerge(pending.from, pending.to),
  });
  const p = q.data;
  const rows: [string, "openings" | "opportunities" | "requirements" | "sales_steps" | "answers"][] = [
    ["Openings", "openings"],
    ["Opportunities", "opportunities"],
    ["Requirements", "requirements"],
    ["Sales steps", "sales_steps"],
    ["India answers", "answers"],
  ];
  return (
    <section
      role="dialog"
      aria-labelledby="merge-title"
      className="bg-white border-2 border-brand rounded-xl p-5 flex flex-col gap-3 shadow-sm"
    >
      <h2 id="merge-title" className="m-0 font-display text-lg font-semibold">
        Join these two names as one company?
      </h2>
      {q.isLoading ? <Loading label="Counting what would move…" /> : null}
      {q.isError ? <ErrorBox error={q.error} /> : null}
      {p ? (
        <>
          {p.already_same ? <p className="m-0 text-sm text-warning">These names are already one company.</p> : null}
          <table className="w-full max-w-[560px] border-collapse text-sm">
            <thead>
              <tr className="text-left text-muted text-xs uppercase tracking-wide">
                <th scope="col" className="py-1.5 pr-2 font-semibold" />
                <th scope="col" className="p-1.5 font-semibold text-right">{p.from.name}</th>
                <th scope="col" className="py-1.5 pl-2 font-semibold text-right">{p.to.name} (kept)</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(([label, k]) => (
                <tr key={k} className="border-t border-line-soft">
                  <th scope="row" className="py-1.5 pr-2 text-left font-medium text-body">{label}</th>
                  <td className="p-1.5 text-right tabular-nums">{p.from[k]}</td>
                  <td className="py-1.5 pl-2 text-right tabular-nums">{p.to[k]}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <ul className="m-0 pl-5 text-sm text-body flex flex-col gap-1">
            <li>
              Everything of <span className="font-semibold">{p.from.name}</span> moves to{" "}
              <span className="font-semibold">{p.to.name}</span>.
            </li>
            {p.same_openings ? (
              <li>{p.same_openings} opening{p.same_openings === 1 ? " was" : "s were"} posted under both names and will count once.</li>
            ) : null}
            {p.joined_opportunities.length ? (
              <li>
                Opportunities in the same skill area become one ({p.joined_opportunities.map((o) => familyLabel(o.role_family)).join(", ")}): the one a
                person already moved is kept.
              </li>
            ) : null}
            <li className="font-semibold text-danger">This cannot be undone: “Separate” later only keeps them apart from then on.</li>
          </ul>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy || p.already_same}
              onClick={onYes}
              className="min-h-10 px-3.5 rounded-lg text-sm font-semibold bg-brand text-white border border-brand disabled:opacity-50"
            >
              {busy ? "Joining…" : "Yes, join them"}
            </button>
            <button type="button" onClick={onNo} className="min-h-10 px-3.5 rounded-lg text-sm font-semibold bg-white border border-line-strong">
              Cancel
            </button>
          </div>
        </>
      ) : null}
    </section>
  );
}
