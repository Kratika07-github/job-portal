import { useQuery } from "@tanstack/react-query";

import { fetchAtsBoards, fetchAtsSummary } from "../api";
import FetchButton from "../components/FetchButton";
import { Card, ErrorBox, Loading, PageHeader, SectionTitle, SourceBadge, StatusPill } from "../components/ui";
import { useSync } from "../hooks/useSync";
import { formatDateTime } from "../lib/format";

function MiniStat({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs text-muted font-medium">{label}</span>
      <span className="font-display text-2xl font-semibold">{value}</span>
    </div>
  );
}

export default function Sources() {
  const { sources, running, start, startError } = useSync();
  const atsSummary = useQuery({ queryKey: ["ats-summary"], queryFn: fetchAtsSummary });
  const atsBoards = useQuery({ queryKey: ["ats-boards"], queryFn: fetchAtsBoards });
  const s = atsSummary.data;

  return (
    <>
      <PageHeader
        title="Sources"
        subtitle={
          sources.data?.scheduler_on
            ? "Public job APIs in the Source Registry · automatic fetch is on"
            : "Public job APIs in the Source Registry · automatic fetch is off (Fetch button only)"
        }
        action={<FetchButton running={running} onClick={start} />}
      />
      {startError ? <ErrorBox error={startError} /> : null}
      {sources.isError ? <ErrorBox error={sources.error} /> : null}
      {sources.isLoading ? <Loading /> : null}

      {sources.data ? (
        <Card className="p-0 overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[880px] border-collapse text-sm">
              <thead>
                <tr className="text-left text-muted text-xs uppercase tracking-wide bg-[#F9FAFB]">
                  <th scope="col" className="px-5 py-2.5 font-semibold">Source</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Method</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Last sync</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Auto fetch</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">New / seen</th>
                  <th scope="col" className="px-3 py-2.5 font-semibold">Failures</th>
                  <th scope="col" className="pl-3 pr-5 py-2.5 font-semibold">Status</th>
                </tr>
              </thead>
              <tbody>
                {sources.data.sources.map((src) => (
                  <tr key={src.name} className="border-t border-line-soft align-top">
                    <td className="px-5 py-3.5">
                      <div className="font-semibold">{src.display_name}</div>
                      <div className="text-xs text-muted break-all">{src.base_url}</div>
                    </td>
                    <td className="px-3 py-3.5 text-body">{src.access_method}</td>
                    <td className="px-3 py-3.5 text-muted">{formatDateTime(src.last_sync_at)}</td>
                    <td className="px-3 py-3.5 text-muted">
                      {src.schedule_hours ? (
                        <>
                          <div>every {src.schedule_hours}h</div>
                          <div className="text-xs">next {formatDateTime(src.next_run_at)}</div>
                        </>
                      ) : (
                        "by hand"
                      )}
                    </td>
                    <td className="px-3 py-3.5">
                      {src.last_new_jobs ?? "—"} <span className="text-muted">/ {src.last_job_count ?? "—"}</span>
                    </td>
                    <td className="px-3 py-3.5">{src.failure_count}</td>
                    <td className="pl-3 pr-5 py-3.5">
                      <StatusPill status={src.status} />
                      {src.last_error ? <div className="mt-1.5 text-xs text-[#B42318] max-w-[260px]">{src.last_error}</div> : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      ) : null}

      <Card className="flex flex-col gap-5">
        <div className="flex flex-col gap-1">
          <SectionTitle>Company ATS boards (Greenhouse, Lever, Ashby)</SectionTitle>
          <p className="m-0 text-sm text-muted">
            Boards come from the seed lists in <code className="text-xs">data/seeds/</code> (
            <code className="text-xs">python -m app.ats.import_seeds</code>) and from checking our companies' names (
            <code className="text-xs">python -m app.ats.discover</code>). Only live, verified boards are fetched.
          </p>
        </div>

        {atsSummary.isError ? <ErrorBox error={atsSummary.error} /> : null}
        {s ? (
          <div className="grid grid-cols-[repeat(auto-fit,minmax(140px,1fr))] gap-4">
            <MiniStat label="Live boards" value={s.boards_by_status.verified ?? 0} />
            <MiniStat label="Greenhouse" value={s.live_by_provider.greenhouse ?? 0} />
            <MiniStat label="Lever" value={s.live_by_provider.lever ?? 0} />
            <MiniStat label="Ashby" value={s.live_by_provider.ashby ?? 0} />
            <MiniStat label="Workday" value={s.live_by_provider.workday ?? 0} />
            <MiniStat label="SmartRecruiters" value={s.live_by_provider.smartrecruiters ?? 0} />
            <MiniStat label="Oracle" value={s.live_by_provider.oracle ?? 0} />
            <MiniStat label="Eightfold" value={s.live_by_provider.eightfold ?? 0} />
            <MiniStat label="Jibe (iCIMS)" value={s.live_by_provider.jibe ?? 0} />
            <MiniStat label="Phenom" value={s.live_by_provider.phenom ?? 0} />
            <MiniStat label="SuccessFactors" value={s.live_by_provider.successfactors ?? 0} />
            <MiniStat label="Radancy" value={s.live_by_provider.radancy ?? 0} />
            <MiniStat label="Careers page" value={s.live_by_provider.careerpage ?? 0} />
            <MiniStat label="Careers sitemap" value={s.live_by_provider.sitemap ?? 0} />
            <MiniStat label="Workable (company)" value={s.live_by_provider.workable_board ?? 0} />
            <MiniStat label="Dayforce" value={s.live_by_provider.dayforce ?? 0} />
            <MiniStat label="CyberCoders" value={s.live_by_provider.cybercoders ?? 0} />
            <MiniStat label="HealthCare Support" value={s.live_by_provider.healthcaresupport ?? 0} />
            <MiniStat label="Adecco Group sites" value={s.live_by_provider.adeccogroup ?? 0} />
            <MiniStat label="Judge Group" value={s.live_by_provider.judge ?? 0} />
            <MiniStat label="Avionte" value={s.live_by_provider.avionte ?? 0} />
            <MiniStat label="Amazon" value={s.live_by_provider.amazon ?? 0} />
            <MiniStat label="Gem" value={s.live_by_provider.gem ?? 0} />
            <MiniStat label="KPMG US" value={s.live_by_provider.kpmg ?? 0} />
            <MiniStat label="Tech Mahindra" value={s.live_by_provider.techmahindra ?? 0} />
            <MiniStat label="GDKN" value={s.live_by_provider.gdkn ?? 0} />
            <MiniStat label="Haley boards" value={s.live_by_provider.haley ?? 0} />
            <MiniStat label="Apple" value={s.live_by_provider.apple ?? 0} />
            <MiniStat label="Paylocity boards" value={s.live_by_provider.paylocity ?? 0} />
            <MiniStat label="Atlassian" value={s.live_by_provider.atlassian ?? 0} />
            <MiniStat label="Collabera" value={s.live_by_provider.collabera ?? 0} />
            <MiniStat label="Recruitee" value={s.live_by_provider.recruitee ?? 0} />
            <MiniStat label="Open jobs on live boards" value={s.live_open_jobs.toLocaleString()} />
            <MiniStat label="Seed boards checked" value={s.seed_boards_checked} />
            <MiniStat label="Empty / not found" value={(s.boards_by_status.empty ?? 0) + (s.boards_by_status.not_found ?? 0)} />
            <MiniStat label="Name-check hit rate" value={`${s.hit_rate}%`} />
          </div>
        ) : null}

        {atsBoards.isLoading ? <Loading /> : null}
        {atsBoards.data && atsBoards.data.length === 0 ? (
          <p className="m-0 text-sm text-muted">No boards found yet.</p>
        ) : null}
        {atsBoards.data && atsBoards.data.length > 0 ? (
          <div className="overflow-x-auto">
            <p className="m-0 mb-2 text-xs text-muted">Top {atsBoards.data.length} live boards by open jobs.</p>
            <table className="w-full min-w-[820px] border-collapse text-sm">
              <thead>
                <tr className="text-left text-muted text-xs uppercase tracking-wide">
                  <th scope="col" className="py-2 pr-3 font-semibold">Company</th>
                  <th scope="col" className="p-2 font-semibold">ATS</th>
                  <th scope="col" className="p-2 font-semibold">Board</th>
                  <th scope="col" className="p-2 font-semibold">Open jobs</th>
                  <th scope="col" className="p-2 font-semibold">Status</th>
                  <th scope="col" className="py-2 pl-2 font-semibold">Last fetched</th>
                </tr>
              </thead>
              <tbody>
                {atsBoards.data.map((b) => (
                  <tr key={b.id} className="border-t border-line-soft align-top">
                    <td className="py-3 pr-3 font-medium">{b.company_name}</td>
                    <td className="p-2"><SourceBadge source={b.provider} /></td>
                    <td className="p-2 text-body">{b.slug}</td>
                    <td className="p-2">{b.open_jobs ?? "—"}</td>
                    <td className="p-2">
                      <span
                        className={`inline-block px-2.5 py-0.5 rounded-full text-xs font-semibold ${
                          b.status === "verified" ? "bg-[#E7F6EC] text-[#11692F]" : "bg-[#FEF3E7] text-[#9A3412]"
                        }`}
                      >
                        {b.status === "verified" ? "Verified" : "Unverified"}
                      </span>
                      {b.verify_reason ? <div className="mt-1 text-xs text-muted max-w-[280px]">{b.verify_reason}</div> : null}
                    </td>
                    <td className="py-3 pl-2 text-muted">{formatDateTime(b.last_synced_at)}</td>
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
