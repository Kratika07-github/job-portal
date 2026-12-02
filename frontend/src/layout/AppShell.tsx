import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";

import type { User } from "../api";
import NotificationBell from "../components/NotificationBell";
import { Icon, type IconName } from "../components/kit";
import { useSavedJobs } from "../lib/saved";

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
    { to: "/opportunities", label: "Opportunities", icon: "trend" },
    { to: "/outlook", label: "Market Intelligence", icon: "chart" },
  ];
  const admin: NavItem[] = user.is_admin
    ? [
        { to: "/sources", label: "Sources", icon: "database" },
        { to: "/admin/users", label: "Users", icon: "users" },
        { to: "/admin/intel-reports", label: "Intel reports", icon: "report" },
      ]
    : [];
  return { workspace, admin };
}

function Logo() {
  return (
    <Link to="/" className="flex items-center gap-2.5 no-underline text-white shrink-0">
      <span aria-hidden="true" className="w-8 h-8 rounded-[10px] bg-brand flex items-center justify-center">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#FFFFFF" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round"><path d="M5 5h14L5 19h14" /></svg>
      </span>
      <span className="text-[18px] font-bold tracking-tight">Ziventra</span>
    </Link>
  );
}

/** Copper & Ink: pill tab bar in the ink header. Active tab is a white pill. */
function PillNav({ items }: { items: NavItem[] }) {
  return (
    <div className="flex items-center gap-0.5 p-1 rounded-full bg-forest-2">
      {items.map((it) => (
        <NavLink
          key={it.to}
          to={it.to}
          end={it.end}
          className={({ isActive }) =>
            `flex items-center gap-1.5 h-9 px-4 rounded-full text-[13px] font-semibold no-underline whitespace-nowrap transition-colors ${
              isActive ? "bg-white text-ink" : "text-[#CFC7BD] hover:text-white hover:bg-forest-3"
            }`
          }
        >
          {it.label}
          {it.badge ? <span className="min-w-5 px-1.5 rounded-full bg-brand text-white text-[11px] font-bold text-center tnum">{it.badge}</span> : null}
        </NavLink>
      ))}
    </div>
  );
}

function AdminMenu({ items }: { items: NavItem[] }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const { pathname } = useLocation();
  const active = items.some((it) => pathname.startsWith(it.to));
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  if (!items.length) return null;
  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        aria-expanded={open}
        aria-haspopup="menu"
        onClick={() => setOpen((v) => !v)}
        className={`flex items-center gap-1 h-11 px-4 rounded-full text-[13px] font-semibold border cursor-pointer transition-colors ${
          active ? "bg-white text-ink border-white" : "bg-forest-2 text-[#CFC7BD] border-forest-3 hover:text-white"
        }`}
      >
        Admin <Icon name="chevronDown" size={15} />
      </button>
      {open ? (
        <div role="menu" className="absolute right-0 top-[calc(100%+8px)] z-50 w-56 p-1.5 rounded-2xl bg-white border border-line shadow-[var(--shadow-pop)] flex flex-col">
          {items.map((it) => (
            <NavLink
              key={it.to}
              to={it.to}
              role="menuitem"
              className={({ isActive }) =>
                `flex items-center gap-2.5 min-h-11 px-3 rounded-xl text-sm no-underline ${isActive ? "bg-brand-soft text-brand-dark font-semibold" : "text-body hover:bg-hover"}`
              }
            >
              <Icon name={it.icon} size={17} />
              {it.label}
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
        aria-label={`Account: ${user.name || user.email}`}
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="w-11 h-11 rounded-full bg-canvas text-ink border-0 flex items-center justify-center text-[13px] font-bold cursor-pointer hover:bg-white"
      >
        {initialsOf(user)}
      </button>
      {open ? (
        <div className="absolute right-0 top-[calc(100%+8px)] z-50 w-72 p-2 rounded-2xl bg-white border border-line shadow-[var(--shadow-pop)] flex flex-col gap-1">
          <div className="flex items-center gap-3 p-2.5 min-w-0">
            <span aria-hidden="true" className="shrink-0 w-10 h-10 rounded-full bg-forest text-white flex items-center justify-center text-sm font-bold">{initialsOf(user)}</span>
            <span className="flex flex-col min-w-0">
              <span className="text-sm font-semibold text-ink truncate">{user.name || user.email.split("@")[0]}</span>
              <span className="text-xs text-muted truncate" title={user.email}>{user.is_admin ? "Admin" : "Member"}{" \u00B7 "}{user.email}</span>
            </span>
          </div>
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

function TopSearch({ onDone }: { onDone?: () => void }) {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const v = q.trim();
    navigate(v ? `/jobs?q=${encodeURIComponent(v)}` : "/jobs");
    onDone?.();
  };
  return (
    <form role="search" onSubmit={submit} className="w-full">
      <label className="flex items-center gap-2.5 h-11 px-4 rounded-full bg-forest-2 border border-forest-3 focus-within:border-brand focus-within:ring-2 focus-within:ring-brand/30">
        <Icon name="search" size={17} className="text-[#CFC7BD]" />
        <span className="sr-only">Search jobs</span>
        <input
          type="search"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search jobs, skills, companies"
          className="flex-1 min-w-0 border-0 outline-none bg-transparent text-sm text-white placeholder:text-on-forest-muted"
        />
      </label>
    </form>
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
      <div className="px-1"><TopSearch onDone={onClose} /></div>
      {group("Workspace", workspace)}
      {admin.length ? group("Admin", admin) : null}
      <div className="mt-auto flex flex-col gap-2">
        <div className="flex items-center gap-3 p-3 rounded-2xl bg-forest-2 min-w-0">
          <span aria-hidden="true" className="shrink-0 w-10 h-10 rounded-full bg-canvas text-ink flex items-center justify-center text-sm font-bold">{initialsOf(user)}</span>
          <span className="flex flex-col min-w-0">
            <span className="text-sm font-semibold text-white truncate">{user.name || user.email.split("@")[0]}</span>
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
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  const { workspace, admin } = useNav(user);
  useEffect(() => setOpen(false), [pathname]);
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
        <div className="flex items-center gap-4 px-4 sm:px-6 h-[72px]">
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
            <PillNav items={workspace} />
          </nav>
          <div className="ml-auto xl:ml-0 flex items-center gap-2">
            <div className="hidden md:block w-[240px] 2xl:w-[300px]"><TopSearch /></div>
            <div className="hidden xl:block"><AdminMenu items={admin} /></div>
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

      <main id="main" className="flex-1 mx-2 sm:mx-3 mb-2 sm:mb-3 rounded-[24px] bg-canvas px-4 sm:px-6 lg:px-9 pt-7 pb-12">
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