/**
 * The few chart types the app needs, drawn as accessible inline SVG (no chart library).
 * Every chart has a text alternative and only shows real values passed in.
 */
import type { ReactNode } from "react";

/** Vertical bars over time (weeks or days) with axis labels, optional range band (forecast) and highlighted last bar. */
export function BarSeries({ data, height = 180, label, valueSuffix = "", highlightLast = true, forecast }: {
  data: { label: string; value: number | null; muted?: boolean }[];
  height?: number;
  label: string;
  valueSuffix?: string;
  highlightLast?: boolean;
  forecast?: { label: string; low: number; high: number; mid: number }[];
}) {
  const all = [...data.map((d) => d.value ?? 0), ...(forecast?.map((f) => f.high) ?? [])];
  const max = Math.max(1, ...all);
  const n = data.length + (forecast?.length ?? 0);
  const W = 640, H = height, padL = 36, padB = 22, padT = 8;
  const bw = (W - padL) / Math.max(n, 1);
  const y = (v: number) => padT + (H - padT - padB) * (1 - v / max);
  const ticks = [0, Math.round(max / 2), max];
  const every = Math.ceil(n / 8);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={H} role="img" aria-label={label} preserveAspectRatio="none" className="overflow-visible">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={padL} x2={W} y1={y(t)} y2={y(t)} stroke="var(--color-line)" strokeDasharray={t === 0 ? undefined : "3 4"} />
          <text x={padL - 6} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--color-muted)">{t.toLocaleString()}</text>
        </g>
      ))}
      {data.map((d, i) => {
        const v = d.value ?? 0;
        const last = highlightLast && i === data.length - 1;
        return (
          <g key={i}>
            <rect
              x={padL + i * bw + bw * 0.18}
              width={bw * 0.64}
              y={y(v)}
              height={Math.max(0, H - padB - y(v))}
              rx={3}
              fill={d.muted || d.value == null ? "var(--color-chart-5)" : last ? "var(--color-forest)" : "var(--color-chart-1)"}
            >
              <title>{`${d.label}: ${d.value == null ? "not counted" : d.value.toLocaleString() + valueSuffix}`}</title>
            </rect>
            {i % every === 0 ? (
              <text x={padL + i * bw + bw / 2} y={H - 6} textAnchor="middle" fontSize="11" fill="var(--color-muted)">{d.label}</text>
            ) : null}
          </g>
        );
      })}
      {forecast?.map((f, j) => {
        const i = data.length + j;
        const cx = padL + i * bw + bw / 2;
        return (
          <g key={`f${j}`}>
            <rect x={padL + i * bw + bw * 0.18} width={bw * 0.64} y={y(f.high)} height={Math.max(0, y(f.low) - y(f.high))} rx={3} fill="var(--color-lime)" opacity={0.55}>
              <title>{`${f.label} forecast: ${f.low.toLocaleString()}–${f.high.toLocaleString()} (mid ${f.mid.toLocaleString()})`}</title>
            </rect>
            <line x1={padL + i * bw + bw * 0.18} x2={padL + i * bw + bw * 0.82} y1={y(f.mid)} y2={y(f.mid)} stroke="var(--color-forest)" strokeWidth={2} />
            {j % every === 0 ? <text x={cx} y={H - 6} textAnchor="middle" fontSize="11" fill="var(--color-muted)">{f.label}</text> : null}
          </g>
        );
      })}
    </svg>
  );
}

/** Small trend line (weeks), optional dashed average and hollow points for weeks that were not counted. */
export function Sparkline({ values, avg, okMask, width = 220, height = 48, label }: {
  values: (number | null)[]; avg?: (number | null)[]; okMask?: boolean[]; width?: number; height?: number; label: string;
}) {
  const nums = [...values, ...(avg ?? [])].filter((v): v is number => v != null);
  // Scale to the data's own range (not from 0) so a weekly trend is readable; a flat series stays centred.
  const hi = Math.max(...nums, 1), lo = Math.min(...nums, hi);
  const pad = Math.max(1, (hi - lo) * 0.15);
  const max = hi + pad, min = Math.max(0, lo - pad);
  const x = (i: number) => (values.length <= 1 ? width / 2 : (i * (width - 6)) / (values.length - 1) + 3);
  const y = (v: number) => height - 4 - ((v - min) / (max - min || 1)) * (height - 8);
  const path = (arr: (number | null)[]) => {
    let d = "", pen = false;
    arr.forEach((v, i) => {
      if (v == null) { pen = false; return; }
      d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      pen = true;
    });
    return d;
  };
  return (
    <svg viewBox={`0 0 ${width} ${height}`} width="100%" height={height} role="img" aria-label={label} preserveAspectRatio="none">
      {avg ? <path d={path(avg)} fill="none" stroke="var(--color-subtle)" strokeWidth={1.4} strokeDasharray="4 4" /> : null}
      <path d={path(values)} fill="none" stroke="var(--color-brand)" strokeWidth={2.2} strokeLinejoin="round" strokeLinecap="round" />
      {values.map((v, i) =>
        v != null && okMask && !okMask[i] ? <circle key={i} cx={x(i)} cy={y(v)} r={3} fill="white" stroke="var(--color-subtle)" /> : null,
      )}
    </svg>
  );
}

/** One horizontal bar split into shares, with a legend. Items with 0 are skipped. */
export function SegmentBar({ items, label, total, columns = 1 }: {
  items: { key: string; label: string; value: number; color: string; href?: string }[];
  label: string;
  total?: number;
  columns?: 1 | 2;
}) {
  const sum = total ?? items.reduce((a, b) => a + b.value, 0);
  const shown = items.filter((i) => i.value > 0);
  if (sum <= 0) return <p className="m-0 text-sm text-muted">No data yet.</p>;
  return (
    <div className="flex flex-col gap-3">
      <div role="img" aria-label={`${label}: ${shown.map((s) => `${s.label} ${s.value}`).join(", ")}`} className="flex h-3.5 rounded-full overflow-hidden gap-[2px] bg-line-soft">
        {shown.map((s) => (
          <span key={s.key} title={`${s.label}: ${s.value.toLocaleString()}`} style={{ width: `${(s.value / sum) * 100}%`, background: s.color }} />
        ))}
      </div>
      <ul className={`m-0 p-0 list-none grid grid-cols-1 ${columns === 2 ? "sm:grid-cols-2" : ""} gap-x-6 gap-y-2`}>
        {items.map((s) => (
          <li key={s.key} className="flex items-center gap-2 text-[13px] min-w-0">
            <span aria-hidden="true" className="w-2.5 h-2.5 rounded-[3px] shrink-0" style={{ background: s.color }} />
            <span className="truncate text-body">{s.label}</span>
            <span className="ml-auto font-semibold tnum text-ink">{s.value.toLocaleString()}</span>
            <span className="w-10 text-right text-xs text-muted tnum">{Math.round((s.value / sum) * 100)}%</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Ranked horizontal bars (top-N lists). */
export function RankList({ items, empty = "No data yet.", format = (n: number) => n.toLocaleString() }: {
  items: { key: string; label: ReactNode; value: number; href?: ReactNode }[];
  empty?: string;
  format?: (n: number) => string;
}) {
  if (items.length === 0) return <p className="m-0 text-sm text-muted">{empty}</p>;
  const max = Math.max(1, ...items.map((i) => i.value));
  return (
    <ol className="m-0 p-0 list-none flex flex-col gap-3">
      {items.map((i, idx) => (
        <li key={i.key} className="flex flex-col gap-1.5">
          <div className="flex items-center gap-3 text-sm">
            <span className="w-5 text-xs font-semibold text-muted tnum">{idx + 1}</span>
            <span className="flex-1 min-w-0 truncate font-semibold text-ink">{i.label}</span>
            <span className="text-muted tnum shrink-0">{format(i.value)}</span>
          </div>
          <div className="ml-8 h-1.5 rounded-full bg-line-soft overflow-hidden">
            <div className="h-full rounded-full bg-brand" style={{ width: `${Math.max(2, Math.round((i.value / max) * 100))}%` }} />
          </div>
        </li>
      ))}
    </ol>
  );
}

/** Median–to–75th-percentile range bars (time to fill). */
export function RangeRows({ rows, unit = "days" }: { rows: { key: string; label: string; median: number | null; p75: number | null; note?: string }[]; unit?: string }) {
  const max = Math.max(1, ...rows.map((r) => r.p75 ?? r.median ?? 0));
  return (
    <ul className="m-0 p-0 list-none flex flex-col gap-3">
      {rows.map((r) => (
        <li key={r.key} className="grid grid-cols-[minmax(120px,200px)_1fr_auto] items-center gap-3 text-sm">
          <span className="truncate font-semibold text-ink">{r.label}</span>
          <span className="relative h-2.5 rounded-full bg-line-soft" aria-hidden="true">
            {r.median != null ? (
              <>
                <span className="absolute top-0 h-full rounded-full bg-chart-2" style={{ left: `${(r.median / max) * 100}%`, width: `${(((r.p75 ?? r.median) - r.median) / max) * 100}%` }} />
                <span className="absolute -top-[3px] w-4 h-4 -ml-2 rounded-full bg-forest border-2 border-white" style={{ left: `${(r.median / max) * 100}%` }} />
              </>
            ) : null}
          </span>
          <span className="text-muted tnum whitespace-nowrap text-[13px]">
            {r.median != null ? `${r.median}–${r.p75 ?? r.median} ${unit}` : r.note ?? "not enough data"}
          </span>
        </li>
      ))}
    </ul>
  );
}
