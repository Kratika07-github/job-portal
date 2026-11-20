export default function FetchButton({ running, onClick }: { running: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={running}
      className="inline-flex items-center gap-2 min-h-11 px-[18px] rounded-lg border-0 bg-brand text-white font-semibold text-sm cursor-pointer disabled:opacity-70 disabled:cursor-wait"
    >
      <svg
        aria-hidden="true"
        width="16"
        height="16"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
        className={running ? "animate-spin" : ""}
      >
        <path d="M21 12a9 9 0 1 1-3-6.7" />
        <path d="M21 4v5h-5" />
      </svg>
      {running ? "Fetching…" : "Fetch latest jobs"}
    </button>
  );
}
