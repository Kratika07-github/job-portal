import { useQuery } from "@tanstack/react-query";

import { fetchAgentsHealth, type HealthLevel } from "../api";
import { Card, ErrorBox, Loading, PageHeader } from "../components/ui";
import { formatDateTime } from "../lib/format";

// Agents health (plan section 8): is every agent running and keeping up? Admins only; refreshes every minute.

const LEVEL: Record<HealthLevel, { label: string; icon: string; cls: string }> = {
  ok: { label: "OK", icon: "✓", cls: "bg-[#E7F6EC] text-[#11692F]" },
  warning: { label: "Warning", icon: "!", cls: "bg-[#FFF4E5] text-[#7A4B00]" },
  critical: { label: "Problem", icon: "✕", cls: "bg-[#FEF3F2] text-[#B42318]" },
  info: { label: "Info", icon: "i", cls: "bg-[#F2F4F7] text-body" },
  off: { label: "Off", icon: "–", cls: "bg-[#F2F4F7] text-muted" },
};

function Badge({ level }: { level: HealthLevel }) {
  const l = LEVEL[level];
  return (
    <span className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-semibold whitespace-nowrap ${l.cls}`}>
      <span aria-hidden="true">{l.icon}</span>
      {l.label}
    </span>
  );
}

export default function AgentsHealth() {
  const q = useQuery({ queryKey: ["agents-health"], queryFn: fetchAgentsHealth, refetchInterval: 60_000 });
  const d = q.data;
  return (
    <>
      <PageHeader
        title="Agents health"
        subtitle={d ? `Checked ${formatDateTime(d.checked_at)} · refreshes every minute` : "Is every agent running and keeping up?"}
        action={
          <button
            type="button"
            onClick={() => q.refetch()}
            disabled={q.isFetching}
            className="min-h-10 px-3.5 rounded-lg text-sm font-semibold bg-white border border-[#D0D5DD] disabled:opacity-50"
          >
            {q.isFetching ? "Checking…" : "Check now"}
          </button>
        }
      />
      {q.isError ? <ErrorBox error={q.error} /> : null}
      {q.isLoading ? <Loading /> : null}
      {d ? (
        <>
          <p
            role="status"
            className={`m-0 px-4 py-3 rounded-lg text-sm font-semibold ${
              d.status === "critical" ? LEVEL.critical.cls : d.status === "warning" ? LEVEL.warning.cls : LEVEL.ok.cls
            }`}
          >
            {d.status === "critical"
              ? "At least one agent has a problem: see below."
              : d.status === "warning"
                ? "At least one agent is behind: see below."
                : "All agents are running and keeping up."}{" "}
            <span className="font-normal">Admins get a bell when an agent turns to Warning or Problem (once a day).</span>
          </p>
          <div className="flex flex-col gap-4">
            {d.agents.map((a) => (
              <Card key={a.agent} className="flex flex-col gap-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="m-0 font-display text-lg font-semibold">
                    Agent {a.agent} · {a.name}
                  </h2>
                  <Badge level={a.status} />
                </div>
                {a.status === "warning" || a.status === "critical" ? <p className="m-0 text-sm text-body">{a.summary}</p> : null}
                <table className="w-full border-collapse text-sm">
                  <tbody>
                    {a.checks.map((c) => (
                      <tr key={c.label} className="border-t border-line-soft align-top">
                        <th scope="row" className="py-2 pr-3 text-left font-medium text-body w-[34%]">
                          {c.label}
                        </th>
                        <td className="py-2 px-3 tabular-nums w-[22%]">{c.value}</td>
                        <td className="py-2 px-3 w-[12%]">
                          <Badge level={c.level} />
                        </td>
                        <td className="py-2 pl-3 text-xs text-muted">{c.note ?? ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Card>
            ))}
          </div>
        </>
      ) : null}
    </>
  );
}
