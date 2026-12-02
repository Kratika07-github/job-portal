import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { fetchJob } from "../api";
import JobView from "../components/jobs/JobView";
import { Button, ErrorState, LoadingRows } from "../components/kit";

export default function JobDetailPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const job = useQuery({ queryKey: ["job", id], queryFn: () => fetchJob(id), enabled: Boolean(id) });
  // Back keeps the Job Explorer filters (history) when the user came from there.
  const back = () => (window.history.length > 1 ? navigate(-1) : navigate("/jobs"));
  return (
    <>
      <Button variant="ghost" icon="arrowLeft" onClick={back} className="self-start -ml-2">Back to jobs</Button>
      {job.isLoading ? <div className="bg-white rounded-2xl border border-line p-6"><LoadingRows rows={8} label="Loading job" /></div> : null}
      {job.isError ? <ErrorState error={job.error} onRetry={() => job.refetch()} /> : null}
      {job.data ? <JobView j={job.data} /> : null}
    </>
  );
}
