import type { NameCount } from "../api";

export function StatCard({ label, value, hint }: { label: string; value: string | number; hint: string }) {
  return (
    <div className="bg-white border border-line rounded-xl p-5 flex flex-col gap-2">
      <span className="text-[13px] text-muted font-medium">{label}</span>
      <span className="font-display text-[32px] font-semibold leading-none">{value}</span>
      <span className="text-xs text-muted">{hint}</span>
    </div>
  );
}

export function RankedBars({ items, emptyText }: { items: NameCount[]; emptyText: string }) {
  if (items.length === 0) return <p className="m-0 text-sm text-muted">{emptyText}</p>;
  const max = Math.max(...items.map((i) => i.count));
  return (
    <ol className="m-0 p-0 list-none flex flex-col gap-3">
      {items.map((i) => (
        <li key={i.name} className="flex flex-col gap-1">
          <div className="flex justify-between gap-3 text-sm">
            <span className="font-medium truncate" title={i.name}>{i.name}</span>
            <span className="text-muted shrink-0">{i.count}</span>
          </div>
          <div className="h-2 rounded-full bg-line-soft overflow-hidden">
            <div className="h-full rounded-full bg-brand" style={{ width: `${Math.round((i.count / max) * 100)}%` }} />
          </div>
        </li>
      ))}
    </ol>
  );
}
