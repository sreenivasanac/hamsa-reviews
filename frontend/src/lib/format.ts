const MONEY = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const NUMBER = new Intl.NumberFormat("en-US");
const DAY = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });

export const number = (n: number) => NUMBER.format(n);
export const usd = (n: number) => (n === 0 ? "Free" : n < 0.005 ? "Under $0.01" : MONEY.format(n));
export const money = (n: number) => MONEY.format(n);
export const count = (n: number, one: string, many = `${one}s`) => `${number(n)} ${n === 1 ? one : many}`;
export const list = (names: string[]) => (names.length < 2 ? (names[0] ?? "") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`);
export const percent = (share: number) => `${Math.round(share * 100)}%`;

/** The calendar day a review site or the server gave, never shifted by the visitor's time zone. Empty for wording such as "2 weeks ago", which was only true when it was read. */
export function day(iso: string | null | undefined): string {
  const date = new Date(`${iso?.slice(0, 10)}T00:00:00Z`);
  return Number.isNaN(date.getTime()) ? "" : DAY.format(date);
}

export function duration(seconds: number): string {
  const minutes = Math.round(seconds / 60);
  if (minutes < 1) return "under a minute";
  return minutes < 90 ? `about ${count(minutes, "minute")}` : `about ${count(Math.round(minutes / 60), "hour")}`;
}

/** How our rating compares with the listed one. */
export function gapText(gap: number | null): string | null {
  if (gap === null) return null;
  const size = Math.abs(gap).toFixed(1);
  return size === "0.0" ? "Same" : `${size} ${gap > 0 ? "lower" : "higher"}`;
}

/** The Monday of an ISO week such as 2026-W34. */
export function weekStart(week: string): Date {
  const [year, number] = week.split("-W").map(Number) as [number, number];
  const fourth = new Date(Date.UTC(year, 0, 4)); // always in week 1
  return new Date(fourth.getTime() + ((number - 1) * 7 - ((fourth.getUTCDay() + 6) % 7)) * 86_400_000);
}
