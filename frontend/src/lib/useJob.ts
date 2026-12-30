import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, type Job, api } from "./api";
import { RECONNECT_SECONDS } from "./constants";

/** Everything the stream has told so far; `steps` remembers how many items each finished step went through. */
export interface JobView { job: Job; steps: Record<string, number> }
type Update = { name: string; data: Partial<Job> & { message?: string } };

/** One stream event applied to what is on screen. */
export function applyEvent(view: JobView | null, { name, data }: Update): JobView | null {
  if (name === "snapshot" || name === "sources_updated" || name === "done" || name === "error") return { job: data as Job, steps: view?.steps ?? {} };
  if (!view) return null;
  if (name === "warning") return view.job.warnings.includes(data.message!) ? view : { ...view, job: { ...view.job, warnings: [...view.job.warnings, data.message!] } };
  const steps = name === "progress" && data.total ? { ...view.steps, [data.label!]: data.total } : view.steps;
  return { job: { ...view.job, ...data }, steps };
}

const EVENTS = ["snapshot", "sources_updated", "progress", "warning", "pangram_token", "done", "error"];

/** Follows a run. `lostFor` counts down to the next attempt while the connection is gone. */
export function useJob(id: string) {
  const [view, setView] = useState<JobView | null>(null);
  const [failure, setFailure] = useState<ApiError | null>(null);
  const [lostFor, setLostFor] = useState<number | null>(null);
  const [attempt, setAttempt] = useState(0);
  const shown = useRef(id);

  useEffect(() => {
    let source: EventSource | null = null;
    let timer: ReturnType<typeof setInterval> | undefined;
    const controller = new AbortController();
    if (shown.current !== id) {
      shown.current = id;
      setView(null);
    }
    setFailure(null);

    const lose = () => {
      source?.close();
      let left = RECONNECT_SECONDS;
      setLostFor(left);
      timer = setInterval(() => {
        left -= 1;
        setLostFor(left);
        if (left <= 0) {
          clearInterval(timer);
          setAttempt((n) => n + 1);
        }
      }, 1000);
    };
    // Asked for first, because a stream that cannot open does not say whether the run is gone or the network is
    api.job(id, controller.signal).then((job) => {
      if (controller.signal.aborted) return;
      setLostFor(null);
      setView((v) => applyEvent(v, { name: "snapshot", data: job }));
      source = new EventSource(api.jobEvents(id));
      for (const name of EVENTS) {
        source.addEventListener(name, (e) => {
          if (!(e instanceof MessageEvent)) return lose(); // the browser's own "error": the connection, not the run
          setView((v) => applyEvent(v, { name, data: JSON.parse(e.data) }));
          if (name === "done" || name === "error") source?.close();
        });
      }
    }, (e) => {
      if (controller.signal.aborted) return;
      if (e instanceof ApiError && e.status === 404) setFailure(e);
      else lose();
    });
    return () => {
      controller.abort();
      source?.close();
      clearInterval(timer);
    };
  }, [id, attempt]);

  const reconnect = useCallback(() => setAttempt((n) => n + 1), []);
  /** A run that had stopped and was started again: its stream had ended, so it is opened anew. */
  const restart = useCallback((job: Job) => {
    setView({ job, steps: {} });
    setAttempt((n) => n + 1);
  }, []);
  return { view, failure, lostFor, reconnect, restart };
}
