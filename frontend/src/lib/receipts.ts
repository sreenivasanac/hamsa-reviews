/** Pangram checks this tab has sent and not collected yet, by business. Kept in memory only: a token opens the check it belongs to. */
import type { Job, PangramCheck } from "./api";

export interface EarlierCheck extends PangramCheck { token: string }
export const openChecks = new Map<string, EarlierCheck>();

/** Called when a run ends, and when a brief opened by its link is run again, because the next run of the same business is another job that knows nothing of this one. */
export function rememberCheck({ place_key, pangram_resume_token: token, pangram_check }: Job): void {
  if (token && pangram_check) openChecks.set(place_key, { ...pangram_check, token });
  else if (token && openChecks.get(place_key)?.token === token) openChecks.delete(place_key);
}

/** A check the next run can collect. A run that sends its token never buys another one. */
export const earlierCheck = (job: Job): EarlierCheck | null =>
  (job.pangram_check && job.pangram_resume_token ? { ...job.pangram_check, token: job.pangram_resume_token } : null) ?? openChecks.get(job.place_key) ?? null;
