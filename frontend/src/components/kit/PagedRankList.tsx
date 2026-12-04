import { useState, type ReactNode } from "react";

import { RankList } from "./charts";
import { Pagination } from "./index";

/** RankList shown a few rows at a time, with the page buttons centred under it. Numbering continues across pages. */
export default function PagedRankList({ items, per = 7, empty }: {
  items: { key: string; label: ReactNode; value: number }[];
  per?: number;
  empty?: string;
}) {
  const [page, setPage] = useState(1);
  const pages = Math.max(1, Math.ceil(items.length / per));
  const cur = Math.min(page, pages);
  const max = Math.max(1, ...items.map((i) => i.value));
  const slice = items.slice((cur - 1) * per, cur * per);
  return (
    <div className="flex flex-col gap-4">
      <ol start={(cur - 1) * per + 1} className="m-0 p-0 list-none flex flex-col gap-3">
        {slice.map((i, idx) => (
          <li key={i.key} className="flex flex-col gap-1.5">
            <div className="flex items-center gap-3 text-sm">
              <span className="w-6 text-xs font-semibold text-muted tnum">{(cur - 1) * per + idx + 1}</span>
              <span className="flex-1 min-w-0 truncate font-semibold text-ink">{i.label}</span>
              <span className="text-muted tnum shrink-0">{i.value.toLocaleString()}</span>
            </div>
            <div className="ml-9 h-1.5 rounded-full bg-line-soft overflow-hidden">
              <div className="h-full rounded-full bg-brand" style={{ width: `${Math.max(2, Math.round((i.value / max) * 100))}%` }} />
            </div>
          </li>
        ))}
      </ol>
      {!items.length ? <RankList items={[]} empty={empty} /> : null}
      {pages > 1 ? <Pagination page={cur} pages={pages} onPage={setPage} summary={`${items.length} in all`} /> : null}
    </div>
  );
}