import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { fetchAdminUsers, type User } from "../api";
import { ButtonLink, Icon } from "../components/kit";
import { formatDateTime, timeAgo } from "../lib/format";
import { useSavedJobs } from "../lib/saved";
import { displayName, titleCase } from "../lib/name";

/*
 * My profile: who I am, my saved jobs (only mine: the list is kept per user) and my account.
 */

const DOT = " \u00B7 ";

export function initials(name: string | null | undefined, fallback = "?") {
  const words = (name || "").split(/[\s._@-]+/).filter(Boolean);
  return ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? "")).toUpperCase() || fallback;
}

function SavedJobsCard() {
  const saved = useSavedJobs();
  return (
    <section aria-labelledby="saved-title" className="bg-white border border-line rounded-[20px] pl-4 sm:pl-6 pr-2 pt-4 sm:pt-6 pb-3 flex flex-col gap-3 h-[420px]">
      <div className="flex items-baseline justify-between gap-2 pr-2 sm:pr-4">
        <h2 id="saved-title" className="m-0 text-lg font-bold">My saved jobs <span className="text-muted font-semibold">{saved.items.length}</span></h2>
        <Link to="/saved" className="text-[13px] font-semibold text-brand no-underline hover:underline whitespace-nowrap">Open list</Link>
      </div>
      {!saved.items.length ? (
        <p className="m-0 pr-4 text-sm text-muted">Nothing saved yet. Use the bookmark on any job to keep it here.</p>
      ) : (
        <ul tabIndex={0} aria-label="Saved jobs, scroll for more" className="cu-scroll m-0 p-0 pr-2 list-none flex-1 min-h-0 overflow-y-auto overscroll-contain">
          {saved.items.map((j) => (
            <li key={j.id} className="flex items-center gap-3 py-2.5 border-t border-line-soft first:border-t-0">
              <span aria-hidden="true" className="w-9 h-9 shrink-0 rounded-full bg-brand text-white flex items-center justify-center text-[13px] font-bold">
                {(j.company ?? "?").trim().charAt(0).toUpperCase() || "?"}
              </span>
              <Link to={`/jobs/${j.id}`} className="flex-1 min-w-0 flex flex-col no-underline text-ink hover:text-brand">
                <span className="text-sm font-semibold truncate">{j.title ?? "(no title)"}</span>
                <span className="text-xs text-muted truncate">{[j.company, j.location].filter(Boolean).join(DOT)}{DOT}saved {timeAgo(j.savedAt)}</span>
              </Link>
              {j.eligibility ? <span className="hidden sm:inline shrink-0 text-[11px] font-bold px-2 py-0.5 rounded-full bg-canvas text-body">{j.eligibility}</span> : null}
              <button type="button" aria-label={`Remove ${j.title ?? "job"} from saved`} onClick={() => saved.remove(j.id)}
                className="w-9 h-9 shrink-0 rounded-full border border-line bg-white text-muted flex items-center justify-center cursor-pointer hover:text-danger hover:border-danger">
                <Icon name="close" size={14} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function AccountCard({ user, created }: { user: User; created: string | null }) {
  const rows: [string, string][] = [
    ["Name", user.name ? titleCase(user.name) : "Not set"],
    ["Email", user.email],
    ["Role", user.is_admin ? "Admin" : "Member"],
    ["User ID", `#${user.id}`],
    ...(created ? [["Member since", formatDateTime(created)] as [string, string]] : []),
  ];
  return (
    <section aria-labelledby="acct" className="bg-white border border-line rounded-[20px] p-4 sm:p-6 flex flex-col gap-4 h-auto lg:h-[420px]">
      <h2 id="acct" className="m-0 text-lg font-bold">Account</h2>
      <dl className="m-0 flex flex-col">
        {rows.map(([k, v]) => (
          <div key={k} className="flex items-center justify-between gap-4 py-3 border-t border-line-soft first:border-t-0 min-w-0">
            <dt className="text-sm text-muted shrink-0">{k}</dt>
            <dd className="m-0 text-sm font-semibold text-ink truncate text-right" title={v}>{v}</dd>
          </div>
        ))}
      </dl>
      <p className="m-0 mt-auto text-xs text-muted">Saved jobs are yours only and kept in this browser. To change your name or password, ask an admin or use "Forgot password" on the sign-in page.</p>
    </section>
  );
}

export default function Profile({ user, onSignOut }: { user: User; onSignOut: () => void }) {
  const team = useQuery({ queryKey: ["admin-users"], queryFn: fetchAdminUsers, enabled: !!user.is_admin });
  const me = team.data?.find((u) => u.id === user.id);
  const name = displayName(user);

  return (
    <>
      <section className="rounded-[24px] zv-hero border border-line text-ink p-5 sm:p-8 flex flex-col md:flex-row md:items-center gap-5">
        <span aria-hidden="true" className="w-20 h-20 sm:w-24 sm:h-24 shrink-0 rounded-full bg-brand text-white flex items-center justify-center text-2xl sm:text-3xl font-bold">{initials(name)}</span>
        <div className="flex-1 min-w-0 flex flex-col gap-1">
          <span className="text-xs font-bold uppercase tracking-[0.08em] text-brand">{user.is_admin ? "Admin" : "Recruiter"}</span>
          <h1 className="m-0 text-[28px] sm:text-[36px] leading-tight font-bold tracking-[-0.03em] break-words">{name}</h1>
          <span className="text-sm text-body break-all">{user.email}{me?.last_login_at ? `${DOT}last sign-in ${formatDateTime(me.last_login_at)}` : ""}</span>
        </div>
        <div className="flex flex-wrap gap-2">
          <ButtonLink to="/jobs" variant="primary" icon="search">Job Explorer</ButtonLink>
          <button type="button" onClick={onSignOut} className="inline-flex items-center gap-2 min-h-11 px-5 rounded-xl border border-line bg-white text-body text-sm font-semibold cursor-pointer hover:bg-hover hover:text-ink">
            <Icon name="logout" size={16} />Sign out
          </button>
        </div>
      </section>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2"><SavedJobsCard /></div>
        <AccountCard user={user} created={me?.created_at ?? null} />
      </div>
    </>
  );
}