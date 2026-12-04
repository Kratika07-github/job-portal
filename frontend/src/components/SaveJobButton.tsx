import { useSavedJobs, type SavedJob } from "../lib/saved";
import { Icon } from "./kit";

/** Bookmark toggle. Saved jobs live only in this browser (see lib/saved.ts). */
export default function SaveJobButton({ job, size = "md" }: { job: Omit<SavedJob, "savedAt">; size?: "sm" | "md" }) {
  const saved = useSavedJobs();
  const on = saved.isSaved(job.id);
  const dim = size === "sm" ? "w-9 h-9" : "w-11 h-11";
  return (
    <button
      type="button"
      aria-pressed={on}
      aria-label={on ? "Remove from saved jobs (this browser)" : "Save job in this browser"}
      title={on ? "Saved in this browser. Click to remove." : "Save in this browser"}
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        saved.toggle(job);
      }}
      className={`${dim} shrink-0 rounded-xl border flex items-center justify-center cursor-pointer transition-colors ${
        on ? "bg-brand-soft border-brand/30 text-brand" : "bg-white border-line text-muted hover:border-brand/40 hover:text-brand"
      }`}
    >
      <Icon name="bookmark" size={size === "sm" ? 15 : 17} className={on ? "fill-current" : ""} />
    </button>
  );
}
