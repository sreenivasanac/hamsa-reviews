import { useCallback, useState } from "react";
import { useNavigate } from "react-router";
import { ApiError, type PlaceBody, api } from "./api";

/** Looks a business up and opens its run. The lookup travels with the page, so an expired run can be started again. */
export function useStartRun() {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const start = useCallback(async (body: PlaceBody) => {
    setBusy(true);
    setError(null);
    try {
      const job = await api.place(body);
      navigate(`/run/${job.job_id}`, { state: { again: "pick" in body ? { pick: body.pick } : body } });
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError("Something went wrong. Try again.", 0));
      setBusy(false);
    }
  }, [navigate]);
  return { start, busy, error, clear: useCallback(() => setError(null), []) };
}
