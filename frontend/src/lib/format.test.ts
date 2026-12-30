import { describe, expect, it } from "vitest";
import { count, day, duration, gapText, list, usd, weekStart } from "./format";

describe("numbers as a visitor reads them", () => {
  it.each([[0, "Free"], [0.0599, "$0.06"], [18.526, "$18.53"], [0.001, "Under $0.01"]])("usd %s", (n, s) => expect(usd(n)).toBe(s));
  it.each([[20, "under a minute"], [60, "about 1 minute"], [323, "about 5 minutes"], [7200, "about 2 hours"]])("%s seconds", (n, s) => expect(duration(n)).toBe(s));
  it.each([[0.9, "0.9 lower"], [-0.2, "0.2 higher"], [0, "Same"], [0.04, "Same"], [null, null]])("gap %s", (n, s) => expect(gapText(n)).toBe(s));
  it("counts", () => expect([count(1, "review"), count(1204, "review")]).toEqual(["1 review", "1,204 reviews"]));
  it("joins names", () => expect([list([]), list(["A"]), list(["A", "B"]), list(["A", "B", "C"])]).toEqual(["", "A", "A and B", "A, B and C"]));
  // A date is a calendar day: it must not slip to the day before west of Greenwich
  it("days", () => expect([day("2026-11-01"), day("2026-12-30T01:00:00+00:00"), day(null)]).toEqual(["Nov 1, 2026", "Dec 30, 2026", ""]));
  it.each([[null], [""], ["2 weeks ago"]])("no calendar day in %s", (x) => expect(day(x)).toBe(""));
  // ISO 8601: 2026 has 53 weeks; its week 1 starts in December 2025
  it.each([["2026-W01", "2025-12-29"], ["2026-W34", "2026-08-17"], ["2026-W53", "2026-12-28"], ["2027-W01", "2027-01-04"]])("week %s", (w, d) => {
    expect(weekStart(w).toISOString().slice(0, 10)).toBe(d);
  });
});
