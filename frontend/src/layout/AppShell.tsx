import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";

import type { User } from "../api";
import NotificationBell from "../components/NotificationBell";
import SmartSearch from "../components/SmartSearch";
import { Icon, type IconName } from "../components/kit";
import { displayName } from "../lib/name";
import { setSavedJobsUser, useSavedJobs } from "../lib/saved";

type NavItem = { to: string; label: string; icon: IconName; end?: boolean; badge?: string };

function initialsOf(user: User) {
  const words = (user.name || user.email.split("@")[0]).split(/[\s._-]+/).filter(Boolean);
  return ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? "")).toUpperCase() || "?";
}

function useNav(user: User) {
  const saved = useSavedJobs();
  const workspace: NavItem[] = [
    { to: "/", label: "Dashboard", icon: "dashboard", end: true },
    { to: "/jobs", label: "Job Explorer", icon: "briefcase" },
    { to: "/saved", label: "Saved", icon: "bookmark", badge: saved.items.length ? String(saved.items.length) : undefined },
    { to: "/targets", label: "Companies", icon: "building" },
    { to: "/command-center", label: "Command Center", icon: "target" },
    { to: "/opportunities", label: "Opportunities", icon: "trend" },
    { to: "/requirements", label: "Requirements", icon: "check" },
    { to: "/outlook", label: "Market Intelligence", icon: "chart" },
  ];
  const admin: NavItem[] = user.is_admin
    ? [
        { to: "/sources", label: "Sources", icon: "database" },
        { to: "/admin/users", label: "Users", icon: "users" },
        { to: "/admin/intel-reports", label: "Intel reports", icon: "report" },
        { to: "/admin/companies", label: "Company records", icon: "layers" },
        { to: "/admin/agents", label: "Agents health", icon: "activity" },
        { to: "/admin/quality", label: "Quality gates", icon: "shield" },
        { to: "/admin/audit", label: "Audit log", icon: "list" },
      ]
    : [];
  // Desktop pill bar: Saved and the newer admin pages sit in the "Activity" menu so the bar stays short.
  const inMore = new Set(["/saved", "/admin/companies", "/admin/agents", "/admin/quality", "/admin/audit"]);
  const pills = workspace.filter((it) => !inMore.has(it.to));
  const more = [...workspace, ...admin].filter((it) => inMore.has(it.to));
  return { workspace, admin, pills, more };
}

function Logo() {
  return (
    <Link to="/" className="flex items-center gap-2.5 no-underline text-white shrink-0">
      <span aria-hidden="true" className="w-8 h-8 rounded-[10px] bg-brand flex items-center justify-center">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#FFFFFF" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round"><path d="M5 5h14L5 19h14" /></svg>
      </span>
      <span className="hidden min-[380px]:inline text-[18px] font-bold tracking-tight">Ziventra</span>
    </Link>
  );
}

/** Copper & Ink: pill tab bar in the ink header. Active tab is a white pill.
 *  compact = icons only (used while the header search is open, so the search gets the room). */
function PillNav({ items, more, compact }: { items: NavItem[]; more: NavItem[]; compact: boolean }) {
  const pill = (isActive: boolean) =>
    `relative flex items-center justify-center gap-1.5 h-9 ${compact ? "w-9 px-0" : "w-9 px-0 min-[1440px]:w-auto min-[1440px]:px-3 2xl:px-4"} rounded-full text-[13px] font-semibold no-underline whitespace-nowrap transition-colors ${
      isActive ? "bg-white text-ink" : "text-[#CFC7BD] hover:text-white hover:bg-forest-3"
    }`;
  return (
    <div className="flex items-center gap-0.5 p-1 rounded-full bg-forest-2 shrink-0">
      {items.map((it) => (
        <NavLink key={it.to} to={it.to} end={it.end} title={it.label} className={({ isActive }) => pill(isActive)}>
          <span className={compact ? "flex" : "flex min-[1440px]:hidden"}><Icon name={it.icon} size={17} /></span>
          <span className={compact ? "sr-only" : "sr-only min-[1440px]:not-sr-only"}>{it.label}</span>
          {it.badge ? (
            <span className={`${compact ? "absolute -top-0.5 -right-0.5" : "absolute -top-0.5 -right-0.5 min-[1440px]:static"} min-w-4 h-4 px-1 rounded-full bg-brand text-white text-[10px] font-bold leading-4 text-center tnum`}>{it.badge}</span>
          ) : null}
        </NavLink>
      ))}
      {more.length ? <ActivityPill items={more} compact={compact} pill={pill} /> : null}
    </div>
  );
}

/** "Activity" pill: Saved jobs for everyone, plus the newer admin pages for admins. */
function ActivityPill({ items, compact, pill }: { items: NavItem[]; compact: boolean; pill: (active: boolean) => string }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const { pathname } = useLocation();
  const active = items.some((it) => pathname === it.to || pathname.startsWith(it.to + "/"));
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="Activity"
        title="Activity"
        onClick={() => setOpen((v) => !v)}
        className={`${pill(active)} border-0 cursor-pointer ${active ? "" : "bg-transparent"}`}
      >
        <span className={compact ? "flex" : "flex min-[1440px]:hidden"}><Icon name="activity" size={17} /></span>
        <span className={compact ? "hidden" : "hidden min-[1440px]:inline-flex items-center gap-1"}>Activity<Icon name="chevronDown" size={14} /></span>
      </button>
      {open ? (
        <div role="menu" className="absolute right-0 top-[calc(100%+10px)] z-50 w-60 p-2 rounded-2xl bg-white border border-line shadow-[var(--shadow-pop)] flex flex-col gap-0.5">
          {items.map((it) => (
            <NavLink
              key={it.to}
              to={it.to}
              role="menuitem"
              className={({ isActive }) => `flex items-center gap-2.5 min-h-10 px-3 rounded-xl text-sm no-underline ${isActive ? "bg-brand-soft text-brand-dark font-semibold" : "text-body font-medium hover:bg-hover"}`}
            >
              <Icon name={it.icon} size={17} />
              <span className="flex-1">{it.label}</span>
              {it.badge ? <span className="min-w-5 px-1.5 rounded-full bg-brand text-white text-[11px] font-bold text-center tnum">{it.badge}</span> : null}
            </NavLink>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function UserMenu({ user, onSignOut }: { user: User; onSignOut: () => void }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        aria-label={`Account: ${displayName(user)}`}
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="w-11 h-11 rounded-full bg-canvas text-ink border-0 flex items-center justify-center text-[13px] font-bold cursor-pointer hover:bg-white"
      >
        {initialsOf(user)}
      </button>
      {open ? (
        <div className="absolute right-0 top-[calc(100%+8px)] z-50 w-[min(18rem,calc(100vw-24px))] p-2 rounded-2xl bg-white border border-line shadow-[var(--shadow-pop)] flex flex-col gap-1">
          <div className="flex items-center gap-3 p-2.5 min-w-0">
            <span aria-hidden="true" className="shrink-0 w-10 h-10 rounded-full bg-forest text-white flex items-center justify-center text-sm font-bold">{initialsOf(user)}</span>
            <span className="flex flex-col min-w-0">
              <span className="text-sm font-semibold text-ink truncate">{displayName(user)}</span>
              <span className="text-xs text-muted truncate" title={user.email}>{user.is_admin ? "Admin" : "Member"}{" \u00B7 "}{user.email}</span>
            </span>
          </div>
          <Link to="/profile" onClick={() => setOpen(false)} className="flex items-center gap-2.5 min-h-11 px-3 rounded-xl text-sm font-medium text-body no-underline hover:bg-hover">
            <Icon name="user" size={17} />
            My profile
          </Link>
          <button
            type="button"
            onClick={onSignOut}
            className="flex items-center gap-2.5 min-h-11 px-3 rounded-xl text-sm font-medium text-body bg-transparent border-0 cursor-pointer hover:bg-hover text-left"
          >
            <Icon name="logout" size={17} />
            Sign out
          </button>
        </div>
      ) : null}
    </div>
  );
}

function DrawerNav({ user, onSignOut, onClose }: { user: User; onSignOut: () => void; onClose: () => void }) {
  const { workspace, admin } = useNav(user);
  const row = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-3 min-h-11 px-3 rounded-xl text-sm no-underline ${isActive ? "bg-white text-ink font-semibold" : "text-on-forest font-medium hover:bg-forest-2 hover:text-white"}`;
  const group = (title: string, items: NavItem[]) => (
    <div className="flex flex-col gap-1">
      <span className="px-3 pb-1 text-[11px] font-bold uppercase tracking-[0.08em] text-on-forest-muted">{title}</span>
      {items.map((it) => (
        <NavLink key={it.to} to={it.to} end={it.end} onClick={onClose} className={row}>
          <Icon name={it.icon} size={18} />
          <span className="flex-1">{it.label}</span>
          {it.badge ? <span className="min-w-6 px-1.5 rounded-full bg-brand text-white text-[11px] font-bold text-center tnum">{it.badge}</span> : null}
        </NavLink>
      ))}
    </div>
  );
  return (
    <nav aria-label="Main" className="h-full flex flex-col gap-6 px-3 py-5 bg-forest overflow-y-auto">
      <div className="flex items-center justify-between px-2">
        <Logo />
        <button type="button" aria-label="Close menu" onClick={onClose} className="w-11 h-11 rounded-full bg-forest-2 border border-forest-3 text-white flex items-center justify-center cursor-pointer">
          <Icon name="close" size={18} />
        </button>
      </div>
      {group("Workspace", workspace)}
      {admin.length ? group("Admin", admin) : null}
      {group("You", [{ to: "/profile", label: "My profile", icon: "user" }])}
      <div className="mt-auto flex flex-col gap-2">
        <div className="flex items-center gap-3 p-3 rounded-2xl bg-forest-2 min-w-0">
          <span aria-hidden="true" className="shrink-0 w-10 h-10 rounded-full bg-canvas text-ink flex items-center justify-center text-sm font-bold">{initialsOf(user)}</span>
          <span className="flex flex-col min-w-0">
            <span className="text-sm font-semibold text-white truncate">{displayName(user)}</span>
            <span className="text-xs text-on-forest-muted truncate" title={user.email}>{user.is_admin ? "Admin" : "Member"}{" \u00B7 "}{user.email}</span>
          </span>
        </div>
        <button type="button" onClick={onSignOut} className="flex items-center gap-3 min-h-11 px-3 rounded-xl text-sm font-medium text-on-forest bg-transparent border-0 cursor-pointer hover:bg-forest-2 hover:text-white text-left">
          <Icon name="logout" size={18} />
          Sign out
        </button>
      </div>
    </nav>
  );
}

/** Signed-in layout (Copper & Ink): ink frame, pill tab bar on top, content on a paper sheet. Drawer below xl. */
export default function AppShell({ user, onSignOut, wide, children }: { user: User; onSignOut: () => void; wide: boolean; children: ReactNode }) {
  setSavedJobsUser(user.id); // saved jobs are per user: switch the list before anything below reads it
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  const { pills, more } = useNav(user);
  const [searching, setSearching] = useState(false); // phone search sheet
  const [searchOpen, setSearchOpen] = useState(false); // header search (tablet and up)
  const searchBox = useRef<HTMLDivElement>(null);
  const onDash = pathname === "/"; // the header search is shown on the dashboard only
  useEffect(() => { setOpen(false); setSearching(false); setSearchOpen(false); }, [pathname]);
  useEffect(() => {
    if (!searchOpen) return;
    const away = (e: MouseEvent) => { if (searchBox.current && !searchBox.current.contains(e.target as Node)) setSearchOpen(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [searchOpen]);
  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [open]);

  return (
    <div className="min-h-screen bg-forest text-ink flex flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[60] focus:bg-white focus:px-3 focus:py-2 focus:rounded-lg">
        Skip to content
      </a>

      <header className="sticky top-0 z-30 bg-forest">
        <div className="flex items-center gap-2 sm:gap-4 px-3 sm:px-6 h-16 sm:h-[72px]">
          <button
            type="button"
            aria-label="Open menu"
            onClick={() => setOpen(true)}
            className="xl:hidden w-11 h-11 rounded-full bg-forest-2 border border-forest-3 flex items-center justify-center cursor-pointer text-white"
          >
            <Icon name="menu" size={20} />
          </button>
          <Logo />
          <nav aria-label="Main" className="hidden xl:flex flex-1 justify-center min-w-0">
            <PillNav items={pills} more={more} compact={searchOpen && onDash} />
          </nav>
          <div className="ml-auto xl:ml-0 flex items-center gap-2">
            {onDash ? (
              <>
                {searchOpen ? (
                  <div ref={searchBox} className="hidden md:flex items-center gap-2 w-[340px] lg:w-[420px] 2xl:w-[480px]">
                    <div className="flex-1 min-w-0"><SmartSearch user={user} autoFocus onDone={() => setSearchOpen(false)} /></div>
                    <button
                      type="button"
                      aria-label="Close search"
                      title="Close search"
                      onClick={() => setSearchOpen(false)}
                      className="w-11 h-11 shrink-0 rounded-full bg-forest-2 border border-forest-3 text-white flex items-center justify-center cursor-pointer hover:bg-forest-3"
                    >
                      <Icon name="close" size={18} />
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    aria-label="Search"
                    title="Search"
                    onClick={() => setSearchOpen(true)}
                    className="hidden md:flex w-11 h-11 rounded-full bg-forest-2 border border-forest-3 items-center justify-center cursor-pointer text-white hover:bg-forest-3"
                  >
                    <Icon name="search" size={18} />
                  </button>
                )}
                <button
                  type="button"
                  aria-label="Search"
                  onClick={() => setSearching(true)}
                  className="md:hidden w-11 h-11 rounded-full bg-forest-2 border border-forest-3 flex items-center justify-center cursor-pointer text-white"
                >
                  <Icon name="search" size={18} />
                </button>
              </>
            ) : null}
            {user.is_admin ? <NotificationBell /> : null}
            <UserMenu user={user} onSignOut={onSignOut} />
          </div>
        </div>
      </header>

      {open ? (
        <div className="xl:hidden fixed inset-0 z-50 flex" role="dialog" aria-modal="true" aria-label="Menu">
          <button type="button" aria-label="Close menu" className="absolute inset-0 bg-forest/60 border-0 cursor-pointer" onClick={() => setOpen(false)} />
          <div className="relative w-[300px] max-w-[85vw] h-full shadow-[var(--shadow-pop)]">
            <DrawerNav user={user} onSignOut={onSignOut} onClose={() => setOpen(false)} />
          </div>
        </div>
      ) : null}

      {searching && onDash ? (
        <div className="md:hidden fixed inset-0 z-50 bg-canvas flex flex-col" role="dialog" aria-modal="true" aria-label="Search">
          <div className="flex items-center gap-2 p-3 bg-forest">
            <div className="flex-1 min-w-0"><SmartSearch user={user} autoFocus onDone={() => setSearching(false)} /></div>
            <button type="button" aria-label="Close search" onClick={() => setSearching(false)} className="w-11 h-11 shrink-0 rounded-full bg-forest-2 border border-forest-3 text-white flex items-center justify-center cursor-pointer">
              <Icon name="close" size={18} />
            </button>
          </div>
          <p className="m-0 px-4 py-3 text-sm text-muted">Search jobs, companies, recruiters, opportunities or any page.</p>
        </div>
      ) : null}

      <main id="main" className="flex-1 min-w-0 mx-1.5 sm:mx-3 mb-1.5 sm:mb-3 rounded-[18px] sm:rounded-[24px] bg-canvas px-3 sm:px-6 lg:px-9 pt-5 sm:pt-7 pb-10 sm:pb-12">
        <div className={`${wide ? "max-w-[1480px]" : "max-w-[1280px]"} mx-auto flex flex-col gap-6`}>{children}</div>
      </main>
    </div>
  );
}

/** Admin pages: the API already refuses non-admins (403); this keeps the screen clear for them too. */
export function RequireAdmin({ user, children }: { user: User; children: ReactNode }) {
  if (user.is_admin) return <>{children}</>;
  return (
    <div className="bg-white border border-line rounded-2xl p-8 flex flex-col items-start gap-3">
      <span className="w-11 h-11 rounded-xl bg-warning-soft text-warning flex items-center justify-center"><Icon name="shield" size={20} /></span>
      <h1 className="m-0 text-xl font-bold">Admins only</h1>
      <p className="m-0 text-sm text-muted">This page is for administrators. Ask an admin if you need access.</p>
      <Link to="/" className="text-sm font-semibold text-brand no-underline hover:underline">Back to dashboard</Link>
    </div>
  );
}