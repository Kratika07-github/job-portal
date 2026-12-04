import { useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import {
  fetchAdminUsers, fetchJobs, fetchOpportunities, fetchTargetContacts, fetchTargets, type User, type VendorContact,
} from "../api";
import { Icon, type IconName } from "./kit";
import { label as labelOf, ROLE_FAMILY_LABELS } from "../lib/format";

/*
 * Smart search: one box that searches everything the app knows about.
 * Pages and actions, jobs (title, skill, company), companies, opportunities, recruiters (contacts of the
 * matching companies) and, for admins, team members. Arrow keys move, Enter opens, Esc closes.
 */

const DOT = " \u00B7 ";

type Hit = { key: string; group: string; icon: IconName; title: string; sub?: string; to: string; meta?: string };

const PAGES: { title: string; sub: string; to: string; icon: IconName; words: string; admin?: boolean }[] = [
  { title: "Dashboard", sub: "Today in numbers", to: "/", icon: "dashboard", words: "home dashboard overview today" },
  { title: "Job Explorer", sub: "All jobs with filters", to: "/jobs", icon: "briefcase", words: "jobs explorer search openings roles" },
  { title: "Deliverable jobs", sub: "Eligible or Likely from India", to: "/jobs?elig=Eligible%2CLikely", icon: "globe", words: "eligible likely india deliverable offshore" },
  { title: "New today", sub: "Jobs posted in the last 24 hours", to: "/jobs?posted=1", icon: "clock", words: "new today fresh latest 24 hours" },
  { title: "Saved jobs", sub: "Jobs you bookmarked", to: "/saved", icon: "bookmark", words: "saved bookmarks favourites favorites" },
  { title: "Companies", sub: "Target companies", to: "/targets", icon: "building", words: "companies targets clients vendors accounts" },
  { title: "Opportunities", sub: "The sales pipeline", to: "/opportunities", icon: "trend", words: "opportunities pipeline sales deals leads" },
  { title: "Market Intelligence", sub: "Trends and forecasts", to: "/outlook", icon: "chart", words: "market intelligence outlook trends forecast demand" },
  { title: "Command Center", sub: "Demand by skill, segment and source", to: "/command-center", icon: "target", words: "command center demand segments skills overview" },
  { title: "Requirements", sub: "Client requirements and sourcing", to: "/requirements", icon: "check", words: "requirements clients sourcing positions roles open" },
  { title: "My profile", sub: "Account and my saved jobs", to: "/profile", icon: "user", words: "profile account me settings saved" },
  { title: "Sources", sub: "Admin: job sources", to: "/sources", icon: "database", words: "sources sync scrapers health", admin: true },
  { title: "Users", sub: "Admin: team members", to: "/admin/users", icon: "users", words: "users team members admin people", admin: true },
  { title: "Reports", sub: "Admin: daily and weekly reports, Job Intelligence", to: "/admin/reports", icon: "report", words: "reports daily weekly intel job intelligence agents", admin: true },
  { title: "Company records", sub: "Admin: merge duplicate companies", to: "/admin/companies", icon: "layers", words: "company records duplicates merge entity", admin: true },
  { title: "Agents health", sub: "Admin: agent runs and status", to: "/admin/agents", icon: "activity", words: "agents health runs status jobs", admin: true },
  { title: "Quality scorecard", sub: "Admin: data quality checks", to: "/admin/reports?tab=scorecard", icon: "shield", words: "quality gates scorecard checks data", admin: true },
  { title: "Audit log", sub: "Admin: who changed what", to: "/admin/audit", icon: "list", words: "audit log history changes", admin: true },
];

function useDebounced(v: string, ms = 250) {
  const [d, setD] = useState(v);
  useEffect(() => {
    const t = setTimeout(() => setD(v), ms);
    return () => clearTimeout(t);
  }, [v, ms]);
  return d;
}

const has = (hay: (string | null | undefined)[], needle: string) => hay.some((h) => (h ?? "").toLowerCase().includes(needle));

function useHits(raw: string, user: User) {
  const q = raw.trim();
  const n = q.toLowerCase();
  const on = q.length >= 2;

  const jobs = useQuery({ queryKey: ["search", "jobs", q], queryFn: () => fetchJobs({ q, page: 1, pageSize: 5 }), enabled: on, staleTime: 60_000 });
  const companies = useQuery({ queryKey: ["search", "targets", q], queryFn: () => fetchTargets({ q }), enabled: on, staleTime: 60_000 });
  const opps = useQuery({ queryKey: ["search", "opps-all"], queryFn: () => fetchOpportunities({ page: 1, pageSize: 100 }), enabled: on, staleTime: 5 * 60_000 });
  const team = useQuery({ queryKey: ["admin-users"], queryFn: fetchAdminUsers, enabled: on && !!user.is_admin, staleTime: 5 * 60_000 });

  // Recruiters: contacts of the best matching companies that have people on file.
  const withPeople = (companies.data ?? []).filter((t) => (t.contacts ?? 0) > 0).slice(0, 3);
  const c0 = useQuery({ queryKey: ["target-contacts", withPeople[0]?.id], queryFn: () => fetchTargetContacts(withPeople[0]!.id), enabled: on && !!withPeople[0], staleTime: 5 * 60_000 });
  const c1 = useQuery({ queryKey: ["target-contacts", withPeople[1]?.id], queryFn: () => fetchTargetContacts(withPeople[1]!.id), enabled: on && !!withPeople[1], staleTime: 5 * 60_000 });
  const c2 = useQuery({ queryKey: ["target-contacts", withPeople[2]?.id], queryFn: () => fetchTargetContacts(withPeople[2]!.id), enabled: on && !!withPeople[2], staleTime: 5 * 60_000 });

  const hits = useMemo<Hit[]>(() => {
    if (!on) return [];
    const out: Hit[] = [];
    PAGES.filter((p) => (!p.admin || user.is_admin) && has([p.title, p.words], n)).slice(0, 4).forEach((p) =>
      out.push({ key: `p-${p.to}`, group: "Pages", icon: p.icon, title: p.title, sub: p.sub, to: p.to }));

    const contactLists: [number | undefined, VendorContact[] | undefined][] = [[withPeople[0]?.id, c0.data], [withPeople[1]?.id, c1.data], [withPeople[2]?.id, c2.data]];
    const people: Hit[] = [];
    for (const [tid, list] of contactLists) {
      if (!tid || !list) continue;
      const direct = list.filter((c) => has([c.name, c.title, c.tech, c.role, c.location], n));
      (direct.length ? direct : list.slice(0, 2)).forEach((c) => people.push({
        key: `r-${tid}-${c.id}`, group: "Recruiters", icon: "user", title: c.name || "Name not given",
        sub: [c.title, c.vendor].filter(Boolean).join(DOT), to: `/recruiters/${tid}/${c.id}`,
      }));
    }
    out.push(...people.slice(0, 5));

    (jobs.data?.items ?? []).forEach((j) => out.push({
      key: `j-${j.id}`, group: "Jobs", icon: "briefcase", title: j.title ?? "(no title)",
      sub: [j.company, j.location_raw].filter(Boolean).join(DOT), to: `/jobs/${j.id}`, meta: j.eligibility ?? undefined,
    }));
    if (jobs.data && jobs.data.total > 5) {
      out.push({ key: "j-all", group: "Jobs", icon: "search", title: `See all ${jobs.data.total.toLocaleString("en-IN")} jobs for "${q}"`, to: `/jobs?q=${encodeURIComponent(q)}` });
    }

    (companies.data ?? []).slice(0, 5).forEach((t) => out.push({
      key: `c-${t.id}`, group: "Companies", icon: "building", title: t.name,
      sub: [t.industry, `${t.jobs_7d} jobs this week`, t.contacts ? `${t.contacts} contacts` : null].filter(Boolean).join(DOT), to: `/companies/${t.id}`,
    }));

    (opps.data?.items ?? []).filter((o) => has([o.company, o.company_key, labelOf(ROLE_FAMILY_LABELS, o.role_family), o.why], n)).slice(0, 4).forEach((o) => out.push({
      key: `o-${o.id}`, group: "Opportunities", icon: "trend", title: `${o.company ?? o.company_key}${DOT}${labelOf(ROLE_FAMILY_LABELS, o.role_family)}`,
      sub: o.recent_openings != null ? `${o.recent_openings} new in 14 days` : undefined, to: `/opportunities?open=${o.id}`, meta: o.score != null ? o.score.toFixed(1) : undefined,
    }));

    (team.data ?? []).filter((u) => has([u.name, u.email], n)).slice(0, 3).forEach((u) => out.push({
      key: `u-${u.id}`, group: "Team", icon: "users", title: u.name || u.email, sub: `${u.is_admin ? "Admin" : "Member"}${DOT}${u.email}`, to: "/admin/users",
    }));
    return out;
  }, [on, n, q, user.is_admin, jobs.data, companies.data, opps.data, team.data, c0.data, c1.data, c2.data, withPeople]);

  const loading = on && (jobs.isFetching || companies.isFetching);
  return { hits, loading, on };
}

/** The search box with its results panel. "light" sits on the dashboard; "dark" is for an ink surface. */
export default function SmartSearch({ user, variant = "dark", autoFocus = false, onDone }: {
  user: User; variant?: "dark" | "light"; autoFocus?: boolean; onDone?: () => void;
}) {
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [cursor, setCursor] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const q = useDebounced(text);
  const { hits, loading, on } = useHits(q, user);

  useEffect(() => setCursor(0), [q]);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);

  const go = (to: string) => {
    navigate(to);
    setOpen(false);
    setText("");
    onDone?.();
  };
  const onKey = (e: ReactKeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); setCursor((c) => Math.min(c + 1, Math.max(0, hits.length - 1))); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setCursor((c) => Math.max(0, c - 1)); }
    else if (e.key === "Escape") { setOpen(false); (e.target as HTMLInputElement).blur(); onDone?.(); }
    else if (e.key === "Enter") {
      e.preventDefault();
      const h = hits[cursor];
      if (h) go(h.to);
      else if (text.trim()) go(`/jobs?q=${encodeURIComponent(text.trim())}`);
    }
  };

  const dark = variant === "dark";
  const groups: [string, Hit[]][] = [];
  hits.forEach((h) => {
    const g = groups.find((x) => x[0] === h.group);
    if (g) g[1].push(h); else groups.push([h.group, [h]]);
  });
  const showPanel = open && text.trim().length >= 2;
  const listId = `search-list-${variant}`;

  return (
    <div ref={box} className="relative w-full">
      <label className={`flex items-center gap-2.5 h-11 px-4 rounded-full border focus-within:border-brand focus-within:ring-2 focus-within:ring-brand/30 ${dark ? "bg-forest-2 border-forest-3" : "bg-white border-line shadow-[var(--shadow-card)]"}`}>
        <Icon name="search" size={17} className={dark ? "text-[#CFC7BD]" : "text-muted"} />
        <span className="sr-only">Search everything</span>
        <input
          type="search"
          role="combobox"
          aria-expanded={showPanel}
          aria-controls={listId}
          aria-autocomplete="list"
          autoFocus={autoFocus}
          value={text}
          onChange={(e) => { setText(e.target.value); setOpen(true); }}
          onFocus={() => setOpen(true)}
          onKeyDown={onKey}
          placeholder="Search jobs, companies, recruiters, pages"
          className={`flex-1 min-w-0 border-0 outline-none bg-transparent text-sm ${dark ? "text-white placeholder:text-on-forest-muted" : "text-ink placeholder:text-subtle"}`}
        />
        {loading ? <span aria-hidden="true" className="w-3.5 h-3.5 rounded-full border-2 border-brand border-t-transparent animate-spin" /> : null}
      </label>

      {showPanel ? (
        <div
          id={listId}
          role="listbox"
          className="absolute right-0 top-[calc(100%+8px)] w-[min(640px,calc(100vw-24px))] max-h-[70vh] shadow-[var(--shadow-pop)] border border-line rounded-2xl z-50 overflow-y-auto bg-white p-2"
        >
          {on && !hits.length && !loading ? (
            <div className="px-3 py-6 text-sm text-muted text-center">
              Nothing found for "{text.trim()}". Press Enter to search all jobs.
            </div>
          ) : null}
          {!hits.length && loading ? <div className="px-3 py-6 text-sm text-muted text-center">{"Searching\u2026"}</div> : null}
          {groups.map(([g, items]) => (
            <div key={g} className="py-1">
              <div className="px-3 pt-2 pb-1 text-[11px] font-bold uppercase tracking-[0.08em] text-muted">{g}</div>
              {items.map((h) => {
                const idx = hits.indexOf(h);
                const active = idx === cursor;
                return (
                  <button
                    key={h.key}
                    type="button"
                    role="option"
                    aria-selected={active}
                    onMouseEnter={() => setCursor(idx)}
                    onClick={() => go(h.to)}
                    className={`w-full flex items-center gap-3 min-h-12 px-3 py-2 rounded-xl border-0 text-left cursor-pointer ${active ? "bg-brand-soft" : "bg-transparent"}`}
                  >
                    <span aria-hidden="true" className={`w-9 h-9 shrink-0 rounded-full flex items-center justify-center ${active ? "bg-brand text-white" : "bg-canvas text-body"}`}>
                      <Icon name={h.icon} size={16} />
                    </span>
                    <span className="flex-1 min-w-0 flex flex-col">
                      <span className="text-sm font-semibold text-ink truncate">{h.title}</span>
                      {h.sub ? <span className="text-xs text-muted truncate">{h.sub}</span> : null}
                    </span>
                    {h.meta ? <span className="shrink-0 text-xs font-bold px-2 py-0.5 rounded-full bg-canvas text-body tnum">{h.meta}</span> : null}
                  </button>
                );
              })}
            </div>
          ))}
          {on ? (
            <div className="hidden sm:flex items-center gap-3 px-3 pt-2 pb-1 mt-1 border-t border-line-soft text-[11px] text-muted">
              <span><kbd className="font-sans font-semibold">{"\u2191 \u2193"}</kbd> move</span>
              <span><kbd className="font-sans font-semibold">Enter</kbd> open</span>
              <span><kbd className="font-sans font-semibold">Esc</kbd> close</span>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}