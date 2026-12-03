import { useEffect, useRef } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { fetchSources, startSync, stopSync } from "../api";

/** Sources list + "fetch latest jobs" action. Polls every 3 s while a sync is running. */
export function useSync() {
  const qc = useQueryClient();

  const sources = useQuery({
    queryKey: ["sources"],
    queryFn: fetchSources,
    refetchInterval: (query) => (query.state.data?.sync_running ? 3000 : false),
  });

  const mutation = useMutation({
    mutationFn: startSync,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["sources"] }),
  });

  const stopMutation = useMutation({
    mutationFn: stopSync,
    onSettled: () => qc.invalidateQueries({ queryKey: ["sources"] }),
  });

  const running = Boolean(sources.data?.sync_running) || mutation.isPending;
  // Stop pressed: stays true until the fetch has really ended (the source being fetched finishes first)
  const stopping = running && (Boolean(sources.data?.sync_stopping) || stopMutation.isPending);

  // When a sync finishes, refresh everything that shows job data.
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && !sources.data?.sync_running) {
      qc.invalidateQueries({ queryKey: ["stats"] });
      qc.invalidateQueries({ queryKey: ["jobs"] });
      qc.invalidateQueries({ queryKey: ["ats-boards"] });
      qc.invalidateQueries({ queryKey: ["ats-summary"] });
      qc.invalidateQueries({ queryKey: ["targets"] });
      qc.invalidateQueries({ queryKey: ["target-summary"] });
    }
    wasRunning.current = Boolean(sources.data?.sync_running);
  }, [sources.data?.sync_running, qc]);

  return {
    sources, running, start: () => mutation.mutate(), startError: mutation.error,
    stopping, stop: () => stopMutation.mutate(), stopError: stopMutation.error,
  };
}
