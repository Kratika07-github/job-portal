/**
 * Saved jobs, kept in this browser (localStorage), one list PER SIGNED-IN USER: what Varsha saves is only
 * shown to Varsha, never to an admin or another user on the same browser. Nothing is sent to the server,
 * so the list does not follow a user to another device, and clearing site data removes it.
 */
import { useSyncExternalStore } from "react";

export type SavedJob = {
  id: number;
  title: string | null;
  company: string | null;
  location: string | null;
  eligibility?: string | null;
  savedAt: string;
};

const BASE_KEY = "ziventra.savedJobs.v2";
const listeners = new Set<() => void>();
let cache: SavedJob[] | null = null;
let userId: number | null = null;
const EMPTY: SavedJob[] = [];

const keyFor = (id: number) => `${BASE_KEY}.user-${id}`;

/** Called by the app shell on every render with the signed-in user; switching user switches the list. */
export function setSavedJobsUser(id: number | null) {
  if (id === userId) return;
  userId = id;
  cache = null;
}

function read(): SavedJob[] {
  if (userId == null) return EMPTY;
  if (cache) return cache;
  try {
    const raw = window.localStorage.getItem(keyFor(userId));
    const parsed = raw ? JSON.parse(raw) : [];
    cache = Array.isArray(parsed) ? parsed.filter((j) => typeof j?.id === "number") : [];
  } catch {
    cache = []; // storage blocked or corrupt: behave as empty
  }
  return cache;
}

function write(items: SavedJob[]) {
  if (userId == null) return; // not signed in: nothing to save to
  cache = items;
  try {
    window.localStorage.setItem(keyFor(userId), JSON.stringify(items));
  } catch {
    /* storage full or blocked: keep the in-memory list for this tab */
  }
  listeners.forEach((l) => l());
}

if (typeof window !== "undefined") {
  window.addEventListener("storage", (e) => {
    if (userId != null && e.key === keyFor(userId)) {
      cache = null;
      listeners.forEach((l) => l());
    }
  });
}

const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => listeners.delete(l);
};

export function useSavedJobs() {
  const items = useSyncExternalStore(subscribe, read, () => []);
  const isSaved = (id: number) => items.some((j) => j.id === id);
  const toggle = (job: Omit<SavedJob, "savedAt">) =>
    write(isSaved(job.id) ? items.filter((j) => j.id !== job.id) : [{ ...job, savedAt: new Date().toISOString() }, ...items]);
  const remove = (id: number) => write(items.filter((j) => j.id !== id));
  const clear = () => write([]);
  return { items, isSaved, toggle, remove, clear };
}