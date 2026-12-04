import { useQuery } from "@tanstack/react-query";

import { fetchTargets, type Target } from "../api";

/*
 * Company logos. We have no logos in our data, only the company's own website for companies on the target list.
 * The logo is that website's icon. We never guess a domain from a job link (it is often the ATS, e.g. greenhouse.io,
 * which would show the wrong logo): no website on file means the initials tile.
 */

const SUFFIX = /\b(inc|llc|ltd|limited|corp|corporation|co|plc|gmbh|pvt|private|group|holdings|the)\b/g;
export const normCompany = (s: string | null | undefined) =>
  (s ?? "").toLowerCase().replace(/[^a-z0-9]+/g, " ").replace(SUFFIX, " ").replace(/\s+/g, " ").trim();

/** "https://www.ey.com/en_in" -> "ey.com"; null when it is not a usable web address. */
export function hostOf(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const h = new URL(/^https?:\/\//i.test(url) ? url : `https://${url}`).hostname.toLowerCase().replace(/^www\./, "");
    return h.includes(".") ? h : null;
  } catch {
    return null;
  }
}

type Lookup = { byName: (name: string | null | undefined) => string | null; byId: (id: number | null | undefined) => string | null };
const EMPTY: Lookup = { byName: () => null, byId: () => null };
const cache = new WeakMap<object, Lookup>(); // one lookup per loaded target list, shared by every row

function build(list: Target[]): Lookup {
  const byName = new Map<string, string>();
  const byId = new Map<number, string>();
  for (const t of list) {
    const host = hostOf(t.website);
    if (!host) continue;
    byId.set(t.id, host);
    const key = normCompany(t.name);
    if (key && !byName.has(key)) byName.set(key, host);
  }
  return {
    byName: (name) => byName.get(normCompany(name)) ?? null,
    byId: (id) => (id != null ? byId.get(id) ?? null : null),
  };
}

/** Website domain by company name or target id, from the target list (cached for 30 minutes). */
export function useCompanyDomains(): Lookup {
  const q = useQuery({ queryKey: ["targets", {}], queryFn: () => fetchTargets({}), staleTime: 30 * 60_000 });
  if (!q.data) return EMPTY;
  let hit = cache.get(q.data);
  if (!hit) {
    hit = build(q.data);
    cache.set(q.data, hit);
  }
  return hit;
}
