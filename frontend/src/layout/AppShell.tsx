import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";

import type { User } from "../api";
import NotificationBell from "../components/NotificationBell";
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
    { to: "/opportunities", label: "Opportunities", icon: "zap" },
    { to: "/requirements", label: "Requirements", icon: "clipboard" },
    { to: "/outlook", label: "Market Intelligence", icon: "chart" },
  ];
  const admin: NavItem[] = user.is_admin
    ? [
        { to: "/sources", label: "Sources", icon: "database" },
        { to: "/admin/users", label: "Users", icon: "users" },
        { to: "/admin/reports", label: "Reports", icon: "report" },
        { to: "/admin/companies", label: "Company records", icon: "layers" },
        { to: "/admin/agents", label: "Agents health", icon: "activity" },
        { to: "/admin/audit", label: "Audit log", icon: "list" },
      ]
    : [];
  // Desktop tab bar: Saved and every admin page sit in the "Activity" menu so the bar stays short.
  const inMore = new Set(["/saved", ...admin.map((it) => it.to)]);
  const pills = workspace.filter((it) => !inMore.has(it.to));
  const more = [...workspace, ...admin].filter((it) => inMore.has(it.to));
  return { workspace, admin, pills, more };
}

function Logo({ subtitle = false }: { subtitle?: boolean }) {
  return (
    <Link to="/" className="flex items-center gap-2.5 no-underline text-ink shrink-0">
      <span aria-hidden="true" className="w-9 h-9 rounded-[10px] bg-brand flex items-center justify-center shadow-[var(--shadow-card)]">
        <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round" className="text-white"><path d="M5 5h14L5 19h14" /></svg>
      </span>
      <span className="hidden min-[380px]:inline text-[19px] font-bold tracking-[-0.02em]">Ziventra</span>
      {subtitle ? (
        <span className="hidden min-[1600px]:flex items-center gap-3 ml-1 text-[13px] font-medium text-muted whitespace-nowrap">
          <span aria-hidden="true" className="w-px h-6 bg-line" />Global Demand Intelligence
        </span>
      ) : null}
    </Link>
  );
}

/** Teal theme: plain tabs on the white header, active tab on a light-teal pill with its icon.
 *  Labels from 1320px; below that (down to the drawer breakpoint) the tabs show icons with a tooltip. */
const tabCls = (isActive: boolean) =>
  `relative flex items-center justify-center gap-2 h-10 w-10 px-0 min-[1320px]:w-auto min-[1320px]:px-3 2xl:px-3.5 rounded-xl text-[14px] no-underline whitespace-nowrap transition-colors ${
    isActive ? "bg-brand-soft text-brand font-semibold" : "text-body font-medium hover:bg-hover hover:text-ink"
  }`;

function TabNav({ items, more }: { items: NavItem[]; more: NavItem[] }) {
  return (
    <div className="flex items-center gap-1 shrink-0">
      {items.map((it) => (
        <NavLink key={it.to} to={it.to} end={it.end} title={it.label} className={({ isActive }) => tabCls(isActive)}>
          {({ isActive }) => (
            <>
              <span className={isActive ? "flex" : "flex min-[1320px]:hidden"}><Icon name={it.icon} size={17} /></span>
              <span className="sr-only min-[1320px]:not-sr-only">{it.label}</span>
            </>
          )}
        </NavLink>
      ))}
      {more.length ? <ActivityMenu items={more} /> : null}
    </div>
  );
}

/** "Activity" menu: Saved jobs for everyone, plus the newer admin pages for admins. */
function ActivityMenu({ items }: { items: NavItem[] }) {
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
        className={`${tabCls(active || open)} border-0 cursor-pointer ${active || open ? "" : "bg-transparent"}`}
      >
        <span className="flex min-[1320px]:hidden"><Icon name="activity" size={17} /></span>
        <span className="hidden min-[1320px]:inline-flex items-center gap-1">Activity<Icon name="chevronDown" size={15} className={open ? "rotate-180 transition-transform" : "transition-transform"} /></span>
      </button>
      {open ? (
        <div role="menu" className="absolute right-0 top-[calc(100%+10px)] z-50 w-60 p-2 rounded-2xl bg-white border border-line shadow-[var(--shadow-pop)] flex flex-col gap-0.5">
          {items.map((it) => (
            <NavLink
              key={it.to}
              to={it.to}
              role="menuitem"
              className={({ isActive }) => `flex items-center gap-2.5 min-h-10 px-3 rounded-xl text-sm no-underline ${isActive ? "bg-brand-soft text-brand font-semibold" : "text-body font-medium hover:bg-hover hover:text-ink"}`}
            >
              <Icon name={it.icon} size={17} />
              <span className="flex-1">{it.label}</span>
              {it.badge ? <span className="min-w-5 px-1.5 rounded-full bg-brand-soft text-brand text-[11px] font-bold text-center tnum">{it.badge}</span> : null}
            </NavLink>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function Avatar({ user, size = "md" }: { user: User; size?: "md" | "lg" }) {
  return (
    <span aria-hidden="true" className={`${size === "lg" ? "w-10 h-10 text-sm" : "w-9 h-9 text-[13px]"} shrink-0 rounded-full bg-brand text-white flex items-center justify-center font-semibold`}>
      {initialsOf(user)}
    </span>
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
        className="h-11 pl-1 pr-1.5 sm:pr-2 rounded-full bg-transparent border-0 flex items-center gap-1 cursor-pointer text-muted hover:bg-hover"
      >
        <Avatar user={user} />
        <Icon name="chevronDown" size={16} className="hidden sm:block" />
      </button>
      {open ? (
        <div className="absolute right-0 top-[calc(100%+8px)] z-50 w-[min(18rem,calc(100vw-24px))] p-2 rounded-2xl bg-white border border-line shadow-[var(--shadow-pop)] flex flex-col gap-1">
          <div className="flex items-center gap-3 p-2.5 min-w-0">
            <Avatar user={user} size="lg" />
            <span className="flex flex-col min-w-0">
              <span className="text-sm font-semibold text-ink truncate">{displayName(user)}</span>
              <span className="text-xs text-muted truncate" title={user.email}>{user.is_admin ? "Admin" : "Member"}{" · "}{user.email}</span>
            </span>
          </div>
          <Link to="/profile" onClick={() => setOpen(false)} className="flex items-center gap-2.5 min-h-11 px-3 rounded-xl text-sm font-medium text-body no-underline hover:bg-hover hover:text-ink">
            <Icon name="user" size={17} />
            My profile
          </Link>
          <button
            type="button"
            onClick={onSignOut}
            className="flex items-center gap-2.5 min-h-11 px-3 rounded-xl text-sm font-medium text-body bg-transparent border-0 cursor-pointer hover:bg-hover hover:text-ink text-left"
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
    `flex items-center gap-3 min-h-11 px-3 rounded-xl text-sm no-underline ${isActive ? "bg-brand-soft text-brand font-semibold" : "text-body font-medium hover:bg-hover hover:text-ink"}`;
  const group = (title: string, items: NavItem[]) => (
    <div className="flex flex-col gap-1">
      <span className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-[0.08em] text-muted">{title}</span>
      {items.map((it) => (
        <NavLink key={it.to} to={it.to} end={it.end} onClick={onClose} className={row}>
          <Icon name={it.icon} size={18} />
          <span className="flex-1">{it.label}</span>
          {it.badge ? <span className="min-w-6 px-1.5 rounded-full bg-brand-soft text-brand text-[11px] font-bold text-center tnum">{it.badge}</span> : null}
        </NavLink>
      ))}
    </div>
  );
  return (
    <nav aria-label="Main" className="h-full flex flex-col gap-6 px-3 py-5 bg-white border-r border-line overflow-y-auto">
      <div className="flex items-center justify-between px-2">
        <Logo />
        <button type="button" aria-label="Close menu" onClick={onClose} className="w-11 h-11 rounded-full bg-white border border-line text-body flex items-center justify-center cursor-pointer hover:bg-hover">
          <Icon name="close" size={18} />
        </button>
      </div>
      {group("Workspace", workspace)}
      {admin.length ? group("Admin", admin) : null}
      {group("You", [{ to: "/profile", label: "My profile", icon: "user" }])}
      <div className="mt-auto flex flex-col gap-2">
        <div className="flex items-center gap-3 p-3 rounded-2xl bg-canvas min-w-0">
          <Avatar user={user} size="lg" />
          <span className="flex flex-col min-w-0">
            <span className="text-sm font-semibold text-ink truncate">{displayName(user)}</span>
            <span className="text-xs text-muted truncate" title={user.email}>{user.is_admin ? "Admin" : "Member"}{" · "}{user.email}</span>
          </span>
        </div>
        <button type="button" onClick={onSignOut} className="flex items-center gap-3 min-h-11 px-3 rounded-xl text-sm font-medium text-body bg-transparent border-0 cursor-pointer hover:bg-hover hover:text-ink text-left">
          <Icon name="logout" size={18} />
          Sign out
        </button>
      </div>
    </nav>
  );
}

/** Signed-in layout (teal theme): white sticky header with tabs, content on the ice-grey canvas. Drawer below xl.
 *  The dashboard has its own big search in the greeting band, so the header has no search. */
export default function AppShell({ user, onSignOut, wide, children }: { user: User; onSignOut: () => void; wide: boolean; children: ReactNode }) {
  setSavedJobsUser(user.id); // saved jobs are per user: switch the list before anything below reads it
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  const { pills, more } = useNav(user);
  useEffect(() => { setOpen(false); }, [pathname]);
  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [open]);

  return (
    <div className="min-h-screen bg-canvas text-ink flex flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[60] focus:bg-white focus:px-3 focus:py-2 focus:rounded-lg">
        Skip to content
      </a>

      <header className="sticky top-0 z-30 bg-white/95 backdrop-blur border-b border-line shadow-[0_1px_2px_rgba(16,24,40,0.03)]">
        <div className="flex items-center gap-2 sm:gap-4 px-3 sm:px-6 h-16">
          <button
            type="button"
            aria-label="Open menu"
            onClick={() => setOpen(true)}
            className="xl:hidden w-11 h-11 rounded-xl bg-white border border-line flex items-center justify-center cursor-pointer text-body hover:bg-hover"
          >
            <Icon name="menu" size={20} />
          </button>
          <Logo subtitle />
          <nav aria-label="Main" className="hidden xl:flex flex-1 justify-center min-w-0">
            <TabNav items={pills} more={more} />
          </nav>
          <div className="ml-auto xl:ml-0 flex items-center gap-1.5 sm:gap-2">
            {user.is_admin ? <NotificationBell /> : null}
            <UserMenu user={user} onSignOut={onSignOut} />
          </div>
        </div>
      </header>

      {open ? (
        <div className="xl:hidden fixed inset-0 z-50 flex" role="dialog" aria-modal="true" aria-label="Menu">
          <button type="button" aria-label="Close menu" className="absolute inset-0 bg-ink/40 border-0 cursor-pointer" onClick={() => setOpen(false)} />
          <div className="relative w-[300px] max-w-[85vw] h-full shadow-[var(--shadow-pop)]">
            <DrawerNav user={user} onSignOut={onSignOut} onClose={() => setOpen(false)} />
          </div>
        </div>
      ) : null}

      <main id="main" className="flex-1 min-w-0 px-3 sm:px-6 lg:px-8 pt-5 sm:pt-6 pb-10 sm:pb-12">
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