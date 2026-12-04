import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  fetchNotifications,
  fetchUnreadCount,
  markAllNotificationsRead,
  markNotificationRead,
  setMutedNotifications,
  type AppNotification,
  type NotificationLevel,
} from "../api";
import { Icon } from "./kit";

/** Admin bell (top right of every page): unread badge (checked every minute), latest notifications, mark read, mute kinds. */

const LEVEL_DOT: Record<NotificationLevel, string> = {
  info: "bg-brand",
  warning: "bg-warning",
  critical: "bg-danger",
};
const LEVEL_TEXT: Record<NotificationLevel, string> = { info: "Info", warning: "Warning", critical: "Critical" };

function ago(iso: string): string {
  const mins = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 60_000));
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.floor(hours / 24);
  return days === 1 ? "yesterday" : `${days} days ago`;
}

export default function NotificationBell() {
  const [open, setOpen] = useState(false);
  const [showMute, setShowMute] = useState(false);
  const [pos, setPos] = useState({ top: 0, left: 0 });
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  const qc = useQueryClient();

  const count = useQuery({ queryKey: ["notifications", "count"], queryFn: fetchUnreadCount, refetchInterval: 60_000 });
  const list = useQuery({ queryKey: ["notifications", "list"], queryFn: fetchNotifications, enabled: open });
  const refresh = () => qc.invalidateQueries({ queryKey: ["notifications"] });

  const readOne = useMutation({ mutationFn: markNotificationRead, onSuccess: refresh });
  const readAll = useMutation({ mutationFn: markAllNotificationsRead, onSuccess: refresh });
  const mute = useMutation({ mutationFn: setMutedNotifications, onSuccess: refresh });

  // Close on Escape or a click outside the bell and the panel.
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        button.current?.focus();
      }
    };
    const onClick = (e: MouseEvent) => {
      const t = e.target as Node;
      if (!panel.current?.contains(t) && !button.current?.contains(t)) setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onClick);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onClick);
    };
  }, [open]);

  const toggle = () => {
    if (!open && button.current) {
      // Fixed on the page under the bell, right edges lined up (the bell sits at the top right).
      const r = button.current.getBoundingClientRect();
      const width = Math.min(380, window.innerWidth - 16);
      setPos({ top: r.bottom + 8, left: Math.max(8, Math.min(r.right - width, window.innerWidth - width - 8)) });
    }
    setShowMute(false);
    setOpen((o) => !o);
  };

  const openItem = (n: AppNotification) => {
    if (!n.read) readOne.mutate(n.id);
    if (n.link) {
      setOpen(false);
      navigate(n.link);
    }
  };

  const unread = count.data?.unread ?? 0;
  const data = list.data;
  const muted = new Set(data?.muted ?? []);

  return (
    <>
      <button
        ref={button}
        type="button"
        onClick={toggle}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"}
        className="relative w-11 h-11 shrink-0 flex items-center justify-center rounded-full bg-transparent border-0 text-body cursor-pointer hover:bg-hover hover:text-ink"
      >
        <Icon name="bell" size={20} />
        {unread > 0 ? (
          <span aria-hidden="true" className="absolute top-1 right-0 translate-x-1/3 min-w-[18px] h-[18px] px-1 rounded-full bg-brand text-white text-[11px] font-semibold leading-[18px] text-center ring-2 ring-white">
            {unread > 99 ? "99+" : unread}
          </span>
        ) : null}
      </button>

      {open ? (
        <div
          ref={panel}
          role="dialog"
          aria-label="Notifications"
          style={{ top: pos.top, left: pos.left, width: Math.min(380, window.innerWidth - 16) }}
          className="fixed z-50 max-h-[min(70vh,calc(100vh-96px))] overflow-hidden flex flex-col bg-white border border-line rounded-xl shadow-[var(--shadow-pop)]"
        >
          <div className="flex items-center justify-between gap-2 px-4 py-3 border-b border-line-soft">
            <h2 className="m-0 text-sm font-semibold text-ink">Notifications</h2>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => readAll.mutate()}
                disabled={!data?.unread || readAll.isPending}
                className="px-2 min-h-8 rounded-md bg-transparent border-0 text-xs font-semibold text-brand cursor-pointer hover:bg-brand-soft disabled:text-muted disabled:cursor-default disabled:hover:bg-transparent"
              >
                Mark all read
              </button>
              <button
                type="button"
                onClick={() => setShowMute((m) => !m)}
                aria-expanded={showMute}
                className="px-2 min-h-8 rounded-md bg-transparent border-0 text-xs font-semibold text-body cursor-pointer hover:bg-canvas"
              >
                {showMute ? "Back" : "Settings"}
              </button>
            </div>
          </div>

          {showMute ? (
            <div className="cu-scroll flex-1 min-h-0 overflow-y-auto"><fieldset className="m-0 border-0 px-4 py-3 flex flex-col gap-2 min-w-0">
              <legend className="p-0 mb-2 text-xs text-muted">Show these notifications (only for you):</legend>
              {Object.entries(data?.kinds ?? {}).map(([kind, label]) => (
                <label key={kind} className="flex items-center gap-2.5 min-h-8 text-sm text-body cursor-pointer">
                  <input
                    type="checkbox"
                    checked={!muted.has(kind)}
                    disabled={mute.isPending}
                    onChange={(e) => {
                      const next = new Set(muted);
                      if (e.target.checked) next.delete(kind);
                      else next.add(kind);
                      mute.mutate([...next]);
                    }}
                    className="w-4 h-4 accent-[var(--color-brand)]"
                  />
                  {label}
                </label>
              ))}
            </fieldset></div>
          ) : (
            <ul className="cu-scroll m-0 p-2 list-none overflow-y-auto flex-1 min-h-0 flex flex-col gap-1.5">
              {list.isLoading ? <li className="px-4 py-6 text-sm text-muted">Loading…</li> : null}
              {list.isError ? <li role="alert" className="px-4 py-6 text-sm text-danger">Could not load notifications.</li> : null}
              {data && !list.isError && data.items.length === 0 ? (
                <li className="px-4 py-8 text-sm text-muted text-center">No notifications yet.</li>
              ) : null}
              {list.isError ? null : data?.items.map((n) => (
                <li key={n.id}>
                  {/* each notification is its own card with space around it; unread ones get a teal tint, border and a "New" dot */}
                  <button
                    type="button"
                    onClick={() => openItem(n)}
                    className={`w-full text-left flex gap-3 px-3.5 py-3 rounded-xl border cursor-pointer transition-colors ${
                      n.read ? "bg-white border-line-soft hover:bg-hover" : "bg-brand-soft/35 border-brand/20 hover:bg-brand-soft/60"
                    }`}
                  >
                    <span aria-hidden="true" className={`mt-1.5 shrink-0 w-2 h-2 rounded-full ${LEVEL_DOT[n.level]}`} />
                    <span className="flex-1 flex flex-col gap-1 min-w-0">
                      <span className="flex items-start gap-2">
                        <span className={`flex-1 text-sm text-ink leading-snug ${n.read ? "font-medium" : "font-semibold"}`}>
                          <span className="sr-only">{LEVEL_TEXT[n.level]}{n.read ? "" : ", unread"}: </span>
                          {n.title}
                        </span>
                        {n.read ? null : <span aria-hidden="true" className="mt-1 shrink-0 w-2 h-2 rounded-full bg-brand" />}
                      </span>
                      {n.message ? <span className="text-[13px] text-body leading-snug break-words line-clamp-3">{n.message}</span> : null}
                      <span className="pt-1 mt-0.5 border-t border-line-soft text-xs text-muted">{ago(n.at)}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : null}
    </>
  );
}
