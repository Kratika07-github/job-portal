import type { NameCount } from "../api";
import { StatCard as KitStatCard } from "./kit";
import { RankList } from "./kit/charts";

export function StatCard({ label, value, hint }: { label: string; value: string | number; hint: string }) {
  return <KitStatCard label={label} value={typeof value === "number" ? value.toLocaleString() : value} hint={hint} />;
}

export function RankedBars({ items, emptyText }: { items: NameCount[]; emptyText: string }) {
  return <RankList items={items.map((i) => ({ key: i.name, label: i.name, value: i.count }))} empty={emptyText} />;
}
