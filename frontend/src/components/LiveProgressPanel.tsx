import { Check, Copy, LoaderCircle, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { copyText } from "@/lib/copy";
import { RUN_KEPT } from "@/lib/constants";
import { duration, number } from "@/lib/format";
import type { JobView } from "@/lib/useJob";
import { cn } from "@/lib/utils";
import { Note } from "./ui/bits";
import { Button } from "./ui/button";

/** The server's steps, in order, and the word for what each one counts. */
const PANGRAM = "Checking long reviews with Pangram";
const STEPS: [string, string][] = [["Reading reviews", "read"], ["Looking at reviewer histories", "read"], ["Saving review photos", "saved"], [PANGRAM, "checked"], ["Judging each review", "judged"], ["Reading Reddit", "read"], ["Writing the brief", ""]];

function StepIcon({ state }: { state: "done" | "now" | "todo" | "stopped" }) {
  if (state === "done") return <Check size={22} aria-label="Done" />;
  if (state === "now") return <LoaderCircle size={22} className="spin" aria-label="Now" />;
  return state === "stopped" ? <TriangleAlert size={22} color="var(--stop)" aria-label="Stopped" /> : <span className="dot" />;
}

export function LiveProgressPanel({ view, startedAt, seconds, lostFor, onReconnect, onRetry }: {
  view: JobView; startedAt: number | null; seconds: number | null; lostFor: number | null; onReconnect: () => void; onRetry: () => void;
}) {
  const { job, steps } = view;
  const stopped = job.stage === "error";
  const at = STEPS.findIndex(([label]) => label === job.label);
  const shown = STEPS.filter(([label]) => label !== PANGRAM || job.label === PANGRAM || PANGRAM in steps);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 5000);
    return () => clearInterval(timer);
  }, []);
  const left = startedAt && seconds ? seconds - (now - startedAt) / 1000 : null;

  return (
    <div className="wrap">
      {stopped ? <Note tone="bad" title={job.error ?? "The run stopped."} action={<Button variant="main" onClick={onRetry}>Try again</Button>} />
        : lostFor !== null && <Note title="Connection lost." action={<Button onClick={onReconnect}>Reconnect</Button>}>The run goes on without this page. Reconnecting in {Math.max(lostFor, 0)} seconds.</Note>}
      {!!job.warnings.length && <Note title={job.warnings[0]!}>{job.warnings.slice(1).join(" ")}</Note>}
      <div className="two">
        <section className="sheet" aria-label="Steps">
          <ol className="steps">
            {shown.map(([label, unit]) => {
              const i = STEPS.findIndex(([x]) => x === label);
              const state = i < at ? "done" : i > at ? "todo" : stopped ? "stopped" : "now";
              const counting = state === "now" && job.total > 0;
              return (
                <li key={label} className={cn(state === "now" || state === "stopped" ? "now" : state === "todo" && "todo")} aria-current={state === "now" ? "step" : undefined}>
                  <StepIcon state={state} />
                  <div><span>{label}</span>{counting && <div className="bar" role="progressbar" aria-label={label} aria-valuenow={job.done} aria-valuemax={job.total}><i style={{ width: `${(100 * job.done) / job.total}%` }} /></div>}</div>
                  <span className="sm">{counting ? `${number(job.done)} of ${number(job.total)}` : state === "stopped" ? "Stopped" : state === "done" && steps[label] && unit ? `${number(steps[label])} ${unit}` : ""}</span>
                </li>
              );
            })}
          </ol>
        </section>
        <aside className="stack !gap-5">
          <section className="sheet">
            {stopped ? <><h2 className="h-small">Stopped</h2><p className="mt-2">Nothing was published. You will need to paste your keys again.</p></> : (
              <>
                <h2 className="h-small">{left === null ? "In progress" : left > 30 ? `${duration(left).replace(/^./, (x) => x.toUpperCase())} left` : "Almost done"}</h2>
                <p className="mt-2">You can close this tab. Anyone with this link can open the run until {RUN_KEPT} after it ends.</p>
                <Button className="mt-4 w-full" onClick={async () => (await copyText(location.href)) ? toast.success("Link copied") : toast.error("The link could not be copied. Copy it from the address bar.")}><Copy size={18} aria-hidden />Copy link</Button>
              </>
            )}
          </section>
        </aside>
      </div>
    </div>
  );
}
