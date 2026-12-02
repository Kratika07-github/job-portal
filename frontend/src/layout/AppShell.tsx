import { useEffect, useState, type FormEvent, type ReactNode } from "react";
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

function NavGroup({ title, items, onNavigate }: { title?: string; items: NavItem[]; onNavigate: () => void }) {
  return (
    <div className="flex flex-col gap-1">
      {title ? <span className="px-3 pb-1 text-[11px] font-bold uppercase tracking-[0.08em] text-on-forest-muted">{title}</span> : null}
      {items.map((it) => (
        <NavLink
          key={it.to}
          to={it.to}
          end={it.end}
          onClick={onNavigate}
          className={({ isActive }) =>
            `group flex items-center gap-3 min-h-11 px-3 rounded-xl text-sm no-underline transition-colors ${
              isActive ? "bg-forest-3 text-white font-semibold" : "text-on-forest font-medium hover:bg-forest-2 hover:text-white"
            }`
          }
        >
          {({ isActive }) => (
            <>
              <Icon name={it.icon} size={18} className={isActive ? "text-lime" : ""} />
              <span className="flex-1">{it.label}</span>
              {it.badge ? (
                <span className="min-w-6 px-1.5 rounded-full bg-forest-2 text-[11px] font-bold text-lime text-center tnum">{it.badge}</span>
              ) : isActive ? (
                <span aria-hidden="true" className="w-1.5 h-1.5 rounded-full bg-lime" />
              ) : null}
            </>
          )}
        </NavLink>
      ))}
    </div>
  );
}

function Sidebar({ user, onSignOut, onNavigate }: { user: User; onSignOut: () => void; onNavigate: () => void }) {
  const saved = useSavedJobs();
  const workspace: NavItem[] = [
    { to: "/", label: "Dashboard", icon: "dashboard", end: true },
    { to: "/jobs", label: "Job Explorer", icon: "briefcase" },
    { to: "/saved", label: "Saved jobs", icon: "bookmark", badge: saved.items.length ? String(saved.items.length) : undefined },
    { to: "/targets", label: "Companies", icon: "building" },
    { to: "/opportunities", label: "Opportunities", icon: "trend" },
    { to: "/outlook", label: "Market Intelligence", icon: "chart" },
  ];
  const admin: NavItem[] = [
    { to: "/sources", label: "Sources", icon: "database" },
    { to: "/admin/users", label: "Users", icon: "users" },
    { to: "/admin/intel-reports", label: "Intel reports", icon: "report" },
  ];
  return (
    <nav aria-label="Main" className="h-full flex flex-col gap-7 px-3 py-5 bg-forest text-on-forest overflow-y-auto">
      <Link to="/" onClick={onNavigate} className="flex items-center gap-3 px-2 no-underline">
        <span aria-hidden="true" className="w-9 h-9 rounded-xl bg-white/10 flex items-center justify-center">
          <span className="w-3.5 h-3.5 rounded-[4px] bg-lime" />
        </span>
        <span className="flex flex-col leading-tight">
          <span className="text-[17px] font-bold tracking-tight text-white">Ziventra</span>
          <span className="text-xs text-on-forest-muted">Job Intelligence</span>
        </span>
      </Link>

      <NavGroup title="Workspace" items={workspace} onNavigate={onNavigate} />
      {user.is_admin ? <NavGroup title="Admin" items={admin} onNavigate={onNavigate} /> : null}

      <div className="mt-auto flex flex-col gap-2">
        <div className="flex items-center gap-3 p-3 rounded-2xl bg-forest-2 min-w-0">
          <span aria-hidden="true" className="shrink-0 w-10 h-10 rounded-full bg-lime text-forest flex items-center justify-center text-sm font-bold">
            {initialsOf(user)}
          </span>
          <span className="flex flex-col min-w-0">
            <span className="text-sm font-semibold text-white truncate">{user.name || user.email.split("@")[0]}</span>
            <span className="text-xs text-on-forest-muted truncate" title={user.email}>{user.is_admin ? "Admin" : "Member"} · {user.email}</span>
          </span>
        </div>
        <button
          type="button"
          onClick={onSignOut}
          className="flex items-center gap-3 min-h-11 px-3 rounded-xl text-sm font-medium text-on-forest bg-transparent border-0 cursor-pointer hover:bg-forest-2 hover:text-white text-left"
        >
          <Icon name="logout" size={18} />
          Sign out
        </button>
      </div>
    </nav>
  );
}

function TopSearch() {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const v = q.trim();
    navigate(v ? `/jobs?q=${encodeURIComponent(v)}` : "/jobs");
  };
  return (
    <form role="search" onSubmit={submit} className="flex-1 max-w-[520px]">
      <label className="flex items-center gap-2.5 h-11 px-3.5 rounded-xl bg-white border border-line focus-within:border-brand focus-within:ring-2 focus-within:ring-brand/20">
        <Icon name="search" size={17} className="text-muted" />
        <span className="sr-only">Search jobs</span>
        <input
          type="search"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search jobs by title, skill or company"
          className="flex-1 min-w-0 border-0 outline-none bg-transparent text-sm text-ink placeholder:text-subtle"
        />
      </label>
    </form>
  );
}

/** Signed-in layout: forest sidebar (drawer on small screens), top bar with search and the admin bell, page content. */
export default function AppShell({ user, onSignOut, wide, children }: { user: User; onSignOut: () => void; wide: boolean; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [open]);

  return (
    <div className="min-h-screen bg-canvas text-ink lg:grid lg:grid-cols-[256px_minmax(0,1fr)]">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[60] focus:bg-white focus:px-3 focus:py-2 focus:rounded-lg">
        Skip to content
      </a>
      <aside className="hidden lg:block bg-forest">
        <div className="sticky top-0 h-screen">
          <Sidebar user={user} onSignOut={onSignOut} onNavigate={() => undefined} />
        </div>
      </aside>

      {open ? (
        <div className="lg:hidden fixed inset-0 z-50 flex" role="dialog" aria-modal="true" aria-label="Menu">
          <button type="button" aria-label="Close menu" className="absolute inset-0 bg-forest/50 border-0 cursor-pointer" onClick={() => setOpen(false)} />
          <div className="relative w-[280px] max-w-[85vw] h-full shadow-[var(--shadow-pop)]">
            <Sidebar user={user} onSignOut={onSignOut} onNavigate={() => setOpen(false)} />
          </div>
        </div>
      ) : null}

      <div className="min-w-0 flex flex-col">
        <header className="sticky top-0 z-30 bg-canvas/90 backdrop-blur border-b border-line">
          <div className="flex items-center gap-3 px-4 sm:px-6 lg:px-8 h-16">
            <button
              type="button"
              aria-label="Open menu"
              onClick={() => setOpen(true)}
              className="lg:hidden w-11 h-11 rounded-xl bg-white border border-line flex items-center justify-center cursor-pointer text-ink"
            >
              <Icon name="menu" size={20} />
            </button>
            <TopSearch />
            <div className="ml-auto flex items-center gap-2">
              {user.is_admin ? <NotificationBell /> : null}
              <span
                title={user.email}
                aria-hidden="true"
                className="hidden sm:flex w-10 h-10 rounded-full bg-forest text-lime items-center justify-center text-sm font-bold"
              >
                {initialsOf(user)}
              </span>
            </div>
          </div>
        </header>
        <main id="main" className="flex-1 px-4 sm:px-6 lg:px-8 pt-6 pb-12">
          <div className={`${wide ? "max-w-[1480px]" : "max-w-[1240px]"} mx-auto flex flex-col gap-6`}>{children}</div>
        </main>
      </div>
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
