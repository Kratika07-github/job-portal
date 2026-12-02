import { useQuery } from "@tanstack/react-query";

import { fetchJob } from "../api";
import JobView from "./jobs/JobView";
import { ErrorState, LoadingRows } from "./kit";

/** The right-hand detail of the Job Explorer split view: one job, compact. */
export default function JobPanel({ id }: { id: number }) {
  const job = useQuery({ queryKey: ["job", String(id)], queryFn: () => fetchJob(id) });
  if (job.isLoading) return <div className="bg-white border border-line rounded-2xl p-6"><LoadingRows rows={8} label="Loading job" /></div>;
  if (job.isError) return <ErrorState error={job.error} onRetry={() => job.refetch()} />;
  return job.data ? <JobView j={job.data} compact /> : null;
}
