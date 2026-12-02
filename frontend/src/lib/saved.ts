/**
 * Saved jobs, kept ONLY in this browser (localStorage). Nothing is sent to the server, so the list
 * is not shared between devices or users of the same browser profile, and clearing site data removes it.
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

const KEY = "ziventra.savedJobs.v1";
const listeners = new Set<() => void>();
let cache: SavedJob[] | null = null;

function read(): SavedJob[] {
  if (cache) return cache;
  try {
    const raw = window.localStorage.getItem(KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    cache = Array.isArray(parsed) ? parsed.filter((j) => typeof j?.id === "number") : [];
  } catch {
    cache = []; // storage blocked or corrupt: behave as empty
  }
  return cache;
}

function write(items: SavedJob[]) {
  cache = items;
  try {
    window.localStorage.setItem(KEY, JSON.stringify(items));
  } catch {
    /* storage full or blocked: keep the in-memory list for this tab */
  }
  listeners.forEach((l) => l());
}

if (typeof window !== "undefined") {
  window.addEventListener("storage", (e) => {
    if (e.key === KEY) {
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
