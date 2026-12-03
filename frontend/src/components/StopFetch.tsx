import { useEffect, useState } from "react";

import { Button } from "./kit";

/**
 * Stop button next to "Fetch latest jobs". The fetch stops only when someone presses it and confirms:
 * the source being fetched finishes and saves what it read, the rest wait for the next fetch.
 */
export default function StopFetch({ running, stopping, onStop }: { running: boolean; stopping: boolean; onStop: () => void }) {
  const [asking, setAsking] = useState(false);
  useEffect(() => {
    if (!running) setAsking(false);
  }, [running]);

  if (!running) return null;
  if (stopping) {
    return (
      <Button variant="danger" icon="close" disabled title="The source being fetched now finishes first">
        Stopping{"…"}
      </Button>
    );
  }
  if (asking) {
    return (
      <span role="group" aria-label="Stop fetching?" className="inline-flex items-center gap-2 h-11 pl-4 pr-1 rounded-full bg-white border border-danger-line">
        <span className="text-[13px] font-semibold text-danger whitespace-nowrap">Stop fetching?</span>
        <button
          type="button"
          onClick={() => { setAsking(false); onStop(); }}
          className="inline-flex items-center justify-center min-h-9 px-3.5 rounded-full text-[13px] font-semibold whitespace-nowrap cursor-pointer bg-danger text-white border border-danger hover:opacity-90"
        >
          Yes, stop
        </button>
        <Button variant="ghost" size="sm" onClick={() => setAsking(false)}>
          Keep going
        </Button>
      </span>
    );
  }
  return (
    <Button variant="danger" icon="close" onClick={() => setAsking(true)} title="Stop this fetch">
      Stop
    </Button>
  );
}
