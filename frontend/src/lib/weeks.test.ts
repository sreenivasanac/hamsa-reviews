import * as fc from "fast-check";
import { expect, it } from "vitest";
import { MAX_WEEKS, weeksOf } from "./weeks";

const row = (week: string, reviews: number, genuine: number, source: "google" | "yelp" = "google", filtered = reviews - genuine) => ({ week, source, reviews, genuine, filtered });

it("adds the sites up and keeps the gaps", () => {
  const weeks = weeksOf([row("2026-W34", 5, 2), row("2026-W34", 3, 1, "yelp"), row("2026-W36", 1, 1)]);
  expect(weeks.map((w) => [w.start.toISOString().slice(0, 10), w.genuine, w.filtered])).toEqual([["2026-08-17", 3, 5], ["2026-08-24", 0, 0], ["2026-08-31", 1, 0]]);
});

it("does not call an unjudged review filtered out", () =>
  expect(weeksOf([row("2026-W34", 3, 1, "google", 1)])).toMatchObject([{ genuine: 1, filtered: 1, unjudged: 1, total: 3 }]));

it("has nothing to draw without dates", () => expect(weeksOf([])).toEqual([]));

it("always draws consecutive weeks, at most a year of them, and loses no review inside it", () => {
  const rows = fc.array(fc.tuple(fc.integer({ min: 1, max: 52 }), fc.integer({ min: 2023, max: 2026 }), fc.nat(9), fc.nat(9)), { minLength: 1 });
  fc.assert(fc.property(rows, (all) => {
    const timeline = all.map(([w, y, genuine, filtered]) => row(`${y}-W${String(w).padStart(2, "0")}`, genuine + filtered, genuine));
    const weeks = weeksOf(timeline);
    expect(weeks.length).toBeLessThanOrEqual(MAX_WEEKS);
    weeks.slice(1).forEach((w, i) => expect(w.start.getTime() - weeks[i]!.start.getTime()).toBe(604_800_000));
    const drawn = new Set(weeks.filter((w) => w.week.includes("W")).map((w) => w.week));
    const sum = (list: { total?: number; reviews?: number }[]) => list.reduce((n, x) => n + (x.total ?? x.reviews ?? 0), 0);
    expect(sum(weeks)).toBe(sum(timeline.filter((t) => drawn.has(t.week))));
  }));
});
