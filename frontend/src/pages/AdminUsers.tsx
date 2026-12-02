import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { fetchAdminUsers, type AdminUser, type User } from "../api";
import { ErrorBox, Loading, PageHeader } from "../components/ui";
import { formatDate, formatDateTime } from "../lib/format";

type Filter = "all" | "admins" | "never";

const FILTERS: { value: Filter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "admins", label: "Admins" },
  { value: "never", label: "Never signed in" },
];

const WEEK = 7 * 24 * 3_600_000;

function ago(iso: string | null): string {
  if (!iso) return "Never";
  const ms = Date.now() - new Date(iso).getTime();
  if (Number.isNaN(ms)) return "Never";
  const min = Math.floor(ms / 60_000);
  if (min < 2) return "Just now";
  if (min < 60) return `${min} minutes ago`;
  const hours = Math.floor(min / 60);
  if (hours < 24) return `${hours} hour${hours === 1 ? "" : "s"} ago`;
  const days = Math.floor(hours / 24);
  if (days === 1) return "Yesterday";
  if (days < 30) return `${days} days ago`;
  return formatDate(iso);
}

function initials(u: AdminUser): string {
  const words = (u.name || u.email.split("@")[0]).split(/[\s._-]+/).filter(Boolean);
  return ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? "")).toUpperCase() || "?";
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="bg-white border border-line rounded-xl p-5 flex flex-col gap-1.5">
      <span className="text-[13px] text-muted font-medium">{label}</span>
      <span className="font-display text-3xl font-semibold">{value}</span>
    </div>
  );
}

function When({ iso }: { iso: string | null }) {
  return (
    <span className="flex flex-col">
      <span className="text-body">{ago(iso)}</span>
      {iso ? <span className="text-xs text-muted">{formatDateTime(iso)}</span> : null}
    </span>
  );
}

export default function AdminUsers({ me }: { me: User }) {
  const [filter, setFilter] = useState<Filter>("all");
  const [q, setQ] = useState("");
  const users = useQuery({ queryKey: ["admin-users"], queryFn: fetchAdminUsers, refetchInterval: 60_000 });

  const list = users.data ?? [];
  const shown = useMemo(() => {
    const term = q.trim().toLowerCase();
    return list.filter(
      (u) =>
        (filter === "all" || (filter === "admins" && u.is_admin) || (filter === "never" && !u.last_login_at)) &&
        (!term || u.email.includes(term) || (u.name ?? "").toLowerCase().includes(term)),
    );
  }, [list, filter, q]);

  const now = Date.now();
  const active = list.filter((u) => {
    const t = u.last_seen_at || u.last_login_at;
    return t && now - new Date(t).getTime() < WEEK;
  }).length;

  return (
    <>
      <PageHeader title="Users" subtitle="Everyone who has signed up, and when they last signed in. Only admins see this page." />
      {users.isLoading ? <Loading /> : null}
      {users.isError ? <ErrorBox error={users.error} /> : null}
      {users.data ? (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <Stat label="Total users" value={list.length} />
            <Stat label="Admins" value={list.filter((u) => u.is_admin).length} />
            <Stat label="Active in last 7 days" value={active} />
            <Stat label="Never signed in" value={list.filter((u) => !u.last_login_at).length} />
          </div>

          <section aria-label="User list" className="bg-white border border-line rounded-xl flex flex-col">
            <div className="flex flex-wrap gap-3 items-center justify-between px-5 py-4 border-b border-line-soft">
              <label className="flex items-center gap-2 min-h-10 px-3 border border-line rounded-lg flex-[1_1_260px] max-w-[360px] text-muted">
                <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="11" cy="11" r="7" /><path d="M21 21l-4.3-4.3" />
                </svg>
                <span className="sr-only">Search users</span>
                <input
                  type="search"
                  value={q}
                  onChange={(e) => setQ(e.target.value)}
                  placeholder="Search name or email"
                  className="border-0 outline-none text-sm flex-1 min-w-0 text-ink bg-transparent"
                />
              </label>
              <div role="group" aria-label="Filter" className="flex gap-1.5 flex-wrap">
                {FILTERS.map((f) => (
                  <button
                    key={f.value}
                    type="button"
                    aria-pressed={filter === f.value}
                    onClick={() => setFilter(f.value)}
                    className={`min-h-9 px-3.5 rounded-full text-[13px] font-semibold cursor-pointer border ${
                      filter === f.value ? "border-brand bg-brand-soft text-brand" : "border-line bg-white text-body"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="relative overflow-x-auto">
              <table className="w-full min-w-[760px] border-collapse text-sm">
                <thead>
                  <tr className="text-left text-muted text-xs uppercase tracking-wide">
                    <th scope="col" className="px-5 py-3 font-semibold">User</th>
                    <th scope="col" className="px-3 py-3 font-semibold">Role</th>
                    <th scope="col" className="px-3 py-3 font-semibold">Joined</th>
                    <th scope="col" className="px-3 py-3 font-semibold">Last sign-in</th>
                    <th scope="col" className="pl-3 pr-5 py-3 font-semibold">Last active</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((u) => (
                    <tr key={u.id} className="border-t border-line-soft">
                      <td className="px-5 py-3.5">
                        <div className="flex items-center gap-3">
                          <span aria-hidden="true" className="w-9 h-9 shrink-0 rounded-full bg-brand-soft text-brand-dark flex items-center justify-center text-[13px] font-semibold">
                            {initials(u)}
                          </span>
                          <span className="flex flex-col min-w-0">
                            <span className="font-semibold">
                              {u.name || u.email.split("@")[0]}
                              {u.id === me.id ? <span className="font-medium text-muted"> (you)</span> : null}
                            </span>
                            <span className="text-[13px] text-muted">{u.email}</span>
                          </span>
                        </div>
                      </td>
                      <td className="px-3 py-3.5">
                        <span
                          className={`inline-block px-2.5 py-0.5 rounded-full text-xs font-semibold ${
                            u.is_admin ? "bg-brand-soft text-brand-dark" : "bg-hover text-body"
                          }`}
                        >
                          {u.is_admin ? "Admin" : "Member"}
                        </span>
                      </td>
                      <td className="px-3 py-3.5 text-body">{formatDate(u.created_at)}</td>
                      <td className="px-3 py-3.5"><When iso={u.last_login_at} /></td>
                      <td className="pl-3 pr-5 py-3.5"><When iso={u.last_seen_at} /></td>
                    </tr>
                  ))}
                  {shown.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="px-5 py-6 text-center text-muted">No users match.</td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
            <p className="m-0 px-5 py-3.5 border-t border-line-soft text-[13px] text-muted">
              Admins are set from the terminal for now. Passwords stay with each user: admins can't see or change them.
            </p>
          </section>
        </>
      ) : null}
    </>
  );
}
