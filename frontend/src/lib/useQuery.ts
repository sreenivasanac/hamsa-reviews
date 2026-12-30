import { useCallback, useEffect, useState } from "react";
import { ApiError } from "./api";

export interface Query<T> { data: T | null; error: ApiError | null; loading: boolean; retry: () => void; /** The answer to an earlier key while this one loads: only to keep a place on screen, never to act on. */ last: T | null }

/** Loads again whenever `key` changes. `data` is only ever the answer to the key asked for now; a late answer is dropped. */
export function useQuery<T>(key: string | null, load: (signal: AbortSignal) => Promise<T>): Query<T> {
  const [state, setState] = useState<{ key: string | null; data: T | null; error: ApiError | null }>({ key: null, data: null, error: null });
  const [attempt, setAttempt] = useState(0);
  const wanted = key === null ? null : `${attempt}:${key}`;
  useEffect(() => {
    if (wanted === null) return;
    const controller = new AbortController();
    load(controller.signal).then(
      (data) => !controller.signal.aborted && setState({ key: wanted, data, error: null }),
      (error) => !controller.signal.aborted && setState({ key: wanted, data: null, error: error instanceof ApiError ? error : new ApiError("Something went wrong. Try again.", 0) }),
    );
    return () => controller.abort();
    // `key` stands for everything `load` closes over
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wanted]);
  const retry = useCallback(() => setAttempt((n) => n + 1), []);
  return { data: state.key === wanted ? state.data : null, last: state.data, error: state.key === wanted ? state.error : null, loading: wanted !== null && state.key !== wanted, retry };
}
