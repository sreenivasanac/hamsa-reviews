import type { Evidence } from "./api";
import { weekStart } from "./format";

export interface Week { week: string; start: Date; genuine: number; filtered: number; unjudged: number; total: number }
const WEEK_MS = 7 * 86_400_000;
export const MAX_WEEKS = 53;

/** One bar for every week of the last year that was read, all sites together. Weeks without reviews keep their gap; weeks before the first review read are left out. */
export function weeksOf(timeline: Evidence["timeline_weekly"]): Week[] {
  const found = new Map<number, Week>();
  for (const { week, reviews, genuine, filtered } of timeline) {
    const start = weekStart(week);
    const sum = found.get(start.getTime()) ?? { week, start, genuine: 0, filtered: 0, unjudged: 0, total: 0 };
    found.set(start.getTime(), { ...sum, genuine: sum.genuine + genuine, filtered: sum.filtered + filtered, unjudged: sum.unjudged + reviews - genuine - filtered, total: sum.total + reviews });
  }
  if (!found.size) return [];
  const last = Math.max(...found.keys());
  const first = Math.max(Math.min(...found.keys()), last - (MAX_WEEKS - 1) * WEEK_MS);
  return Array.from({ length: (last - first) / WEEK_MS + 1 }, (_, i) => {
    const at = first + i * WEEK_MS;
    return found.get(at) ?? { week: new Date(at).toISOString().slice(0, 10), start: new Date(at), genuine: 0, filtered: 0, unjudged: 0, total: 0 };
  });
}
