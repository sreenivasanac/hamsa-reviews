import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { LiveProgressPanel } from "@/components/LiveProgressPanel";
import { RunSetupPanel } from "@/components/RunSetupPanel";
import { Lone, Shell } from "@/components/Shell";
import { FieldError, Note, Skeleton } from "@/components/ui/bits";
import { Button } from "@/components/ui/button";
import type { PlaceBody } from "@/lib/api";
import { APP_NAME, RUN_KEPT } from "@/lib/constants";
import { rememberCheck } from "@/lib/receipts";
import { useJob } from "@/lib/useJob";
import { useStartRun } from "@/lib/useStartRun";

export const RunPage = () => {
  const { jobId } = useParams();
  return <Run key={jobId} id={jobId!} />;
};

function Run({ id }: { id: string }) {
  const { view, failure, lostFor, reconnect, restart } = useJob(id);
  const [setupAgain, setSetupAgain] = useState(false);
  const [timing, setTiming] = useState<{ startedAt: number; seconds: number } | null>(null);
  const navigate = useNavigate();
  const job = view?.job;
  const done = job?.stage === "done";

  useEffect(() => { if (job?.stage === "done" || job?.stage === "error") rememberCheck(job); }, [job]);
  useEffect(() => {
    if (!done || !job) return;
    // A private brief is found through its run; a public one stands on its own, and notes on this run's bill go to this visitor only
    navigate(`/brief/${job.place_key}${job.focused_brief ? `?job=${job.job_id}` : ""}`, { replace: true, state: { notes: job.warnings.filter((w) => !job.result?.warnings.includes(w)) } });
  }, [done, job, navigate]);

  const working = job?.stage === "working" || (job?.stage === "error" && !setupAgain);
  const title = !job ? "" : job.stage === "error" && !setupAgain ? "Your brief stopped" : working || done ? "Writing your brief" : "Set up this brief";
  useEffect(() => {
    document.title = `${job?.stage === "error" ? "Stopped" : "Run"}${job?.place.name ? `, ${job.place.name}` : ""} | ${APP_NAME}`;
  }, [job?.stage, job?.place.name]);

  if (failure) return <Expired />;
  return (
    <Shell band={
      <div className="wrap"><div className="compact !pb-7"><div>
        {job ? <><p className="biz">{job.place.name}</p><h1>{title}</h1></> : <><Skeleton h={26} w={220} /><Skeleton h={38} w={300} mt={6} /></>}
      </div></div></div>
    }>
      {!view || !job ? (
        <div className="wrap">
          {lostFor !== null && <Note title="The server could not be reached." action={<Button onClick={reconnect}>Try now</Button>}>Trying again in {Math.max(lostFor, 0)} seconds.</Note>}
          <div className="two"><div className="sheet"><Skeleton h={28} w="50%" /><Skeleton h={44} mt={22} /><Skeleton h={44} mt={14} /><Skeleton h={44} mt={14} /></div><div className="sheet"><Skeleton h={28} w="55%" /><Skeleton h={18} mt={22} /><Skeleton h={18} w="80%" mt={14} /></div></div>
        </div>
      ) : working || done ? (
        <LiveProgressPanel view={view} startedAt={timing?.startedAt ?? null} seconds={timing?.seconds ?? null} lostFor={lostFor} onReconnect={reconnect} onRetry={() => setSetupAgain(true)} />
      ) : (
        <RunSetupPanel job={job} onStarted={(started, seconds) => { setSetupAgain(false); setTiming({ startedAt: Date.now(), seconds }); restart(started); window.scrollTo(0, 0); }} />
      )}
    </Shell>
  );
}

function Expired() {
  const again = (useLocation().state as { again?: PlaceBody } | null)?.again; // kept by this tab only, so a shared link goes home instead
  const { start, busy, error } = useStartRun();
  return (
    <Lone title="This run has expired" actions={
      <>
        {again ? <Button variant="main" disabled={busy} onClick={() => start(again)}>Start a fresh run</Button> : <Link className="btn main" to="/">Start a fresh run</Link>}
        <Link className="btn" to="/#briefs">Browse briefs</Link>
        {error && <FieldError>{error.message}</FieldError>}
      </>
    }>A run can be opened for {RUN_KEPT} after it ends. Your keys and what you typed were never stored.</Lone>
  );
}
