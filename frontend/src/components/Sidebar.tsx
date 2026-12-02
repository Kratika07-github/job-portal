import { NavLink } from "react-router-dom";

import type { User } from "../api";

const linkBase = "flex items-center gap-2.5 min-h-11 px-3 rounded-lg text-sm no-underline";
const linkClass = ({ isActive }: { isActive: boolean }) =>
  isActive ? `${linkBase} bg-brand-soft text-brand font-semibold` : `${linkBase} text-body font-medium hover:bg-canvas`;

export default function Sidebar({ user, onSignOut }: { user: User; onSignOut: () => void }) {
  const words = (user.name || user.email.split("@")[0]).split(/[\s._-]+/).filter(Boolean);
  const initials = ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? "")).toUpperCase() || "?";
  return (
    <nav aria-label="Main" className="flex-[1_1_220px] max-w-full box-border bg-white border-r border-line px-4 py-6 flex flex-col gap-7 lg:sticky lg:top-0 lg:h-screen lg:self-start lg:overflow-y-auto">
      <div className="flex items-center gap-2.5 px-2">
        <div aria-hidden="true" className="w-8 h-8 rounded-lg bg-brand text-white flex items-center justify-center font-display font-bold">
          Z
        </div>
        <div className="flex flex-col">
          <span className="font-display font-semibold text-[15px]">Ziventra</span>
          <span className="text-xs text-muted">Job Intelligence</span>
        </div>
      </div>

      <div className="flex flex-col gap-1">
        <NavLink to="/" end className={linkClass}>
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <rect x="3" y="3" width="7" height="9" rx="1" /><rect x="14" y="3" width="7" height="5" rx="1" />
            <rect x="14" y="12" width="7" height="9" rx="1" /><rect x="3" y="16" width="7" height="5" rx="1" />
          </svg>
          Dashboard
        </NavLink>
        <NavLink to="/command-center" className={linkClass}>
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="12" cy="12" r="9" /><path d="M12 12l4-4" /><path d="M12 3v2M21 12h-2M12 21v-2M3 12h2" />
          </svg>
          Command Center
        </NavLink>
        <NavLink to="/jobs" className={linkClass}>
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <rect x="3" y="7" width="18" height="13" rx="2" /><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
          </svg>
          Jobs
        </NavLink>
        <NavLink to="/targets" className={linkClass}>
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="12" cy="12" r="9" /><circle cx="12" cy="12" r="5" /><circle cx="12" cy="12" r="1" />
          </svg>
          Targets
        </NavLink>
        <NavLink to="/opportunities" className={linkClass}>
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M3 17l6-6 4 4 8-8" /><path d="M14 7h7v7" />
          </svg>
          Opportunities
        </NavLink>
        <NavLink to="/requirements" className={linkClass}>
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M9 4h6a1 1 0 0 1 1 1v1H8V5a1 1 0 0 1 1-1z" /><path d="M16 5h2a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h2" />
            <path d="M9 13l2 2 4-4" />
          </svg>
          Requirements
        </NavLink>
        <NavLink to="/outlook" className={linkClass}>
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M3 3v18h18" /><path d="M7 15l4-4 3 3 5-6" /><path d="M16 8h3v3" strokeDasharray="2 2" />
          </svg>
          Demand outlook
        </NavLink>
      </div>
      {user.is_admin ? (
        <div className="flex flex-col gap-1">
          <span className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-wider text-muted">Admin</span>
          <NavLink to="/sources" className={linkClass}>
            <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <ellipse cx="12" cy="5" rx="8" ry="3" /><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5" /><path d="M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6" />
            </svg>
            Sources
          </NavLink>
          <NavLink to="/admin/users" className={linkClass}>
            <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" /><circle cx="9" cy="7" r="4" />
              <path d="M22 21v-2a4 4 0 0 0-3-3.87" /><path d="M16 3.13a4 4 0 0 1 0 7.75" />
            </svg>
            Users
          </NavLink>
          <NavLink to="/admin/companies" className={linkClass}>
            <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <rect x="3" y="7" width="7" height="14" rx="1" /><rect x="14" y="3" width="7" height="18" rx="1" /><path d="M10 12h4" />
            </svg>
            Companies
          </NavLink>
          <NavLink to="/admin/agents" className={linkClass}>
            <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M3 12h4l3-8 4 16 3-8h4" />
            </svg>
            Agents health
          </NavLink>
          <NavLink to="/admin/quality" className={linkClass}>
            <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 3l7 3v5c0 5-3.5 8.5-7 10-3.5-1.5-7-5-7-10V6z" /><path d="M9 12l2 2 4-4" />
            </svg>
            Quality gates
          </NavLink>
          <NavLink to="/admin/audit" className={linkClass}>
            <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z" /><path d="M14 3v6h6" /><path d="M8 13h8M8 17h5" />
            </svg>
            Audit log
          </NavLink>
          <NavLink to="/admin/intel-reports" className={linkClass}>
            <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M3 3v18h18" /><path d="M7 15l4-4 3 3 5-6" />
            </svg>
            Intel reports
          </NavLink>
        </div>
      ) : null}
      <div className="mt-auto flex flex-col gap-1 pt-4 border-t border-line-soft">
        <div className="flex items-center gap-3 px-2 py-1.5 min-w-0">
          <span aria-hidden="true" className="shrink-0 w-9 h-9 rounded-full bg-brand-soft text-brand-dark flex items-center justify-center text-sm font-semibold">
            {initials}
          </span>
          <span className="flex flex-col min-w-0">
            <span className="text-sm font-semibold text-ink truncate">{user.name || user.email.split("@")[0]}</span>
            <span className="text-xs text-muted truncate" title={user.email}>{user.is_admin ? "Admin · " : ""}{user.email}</span>
          </span>
        </div>
        <button type="button" onClick={onSignOut} className={`${linkBase} text-body font-medium hover:bg-canvas bg-transparent border-0 cursor-pointer w-full text-left`}>
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" /><path d="M16 17l5-5-5-5" /><path d="M21 12H9" />
          </svg>
          Sign out
        </button>
      </div>
    </nav>
  );
}
