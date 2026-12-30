/** Pangram checks this tab has paid for and not collected yet, by business. Kept in memory only: a token opens the check it belongs to. */
import type { Job } from "./api";

export const openChecks = new Map<string, string>();

/** Called when a run ends, because the next run of the same business is another job that knows nothing of this one. */
export function rememberCheck({ place_key, pangram_resume_token: token, pangram_open }: Job): void {
  if (token && pangram_open) openChecks.set(place_key, token);
  else if (token && openChecks.get(place_key) === token) openChecks.delete(place_key);
}

/** The token of a check that is paid already, so the next run neither pays nor needs credit for it. */
export const paidCheck = (job: Job): string | null => (job.pangram_open ? job.pangram_resume_token : null) ?? openChecks.get(job.place_key) ?? null;
