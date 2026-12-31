import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, type TooltipContentProps, XAxis, YAxis } from "recharts";
import { count } from "@/lib/format";
import type { Week } from "@/lib/weeks";

const date = (d: Date, options: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("en-US", { timeZone: "UTC", ...options }).format(d);
const long = (d: Date) => date(d, { month: "short", day: "numeric", year: "numeric" });

function Tip({ active, payload }: TooltipContentProps) {
  const week = payload?.[0]?.payload as Week | undefined;
  return active && week ? <div className="tip"><b>Week of {long(week.start)}</b>{count(week.genuine, "genuine review")}<br />{week.filtered} filtered out{week.unjudged > 0 && <><br />{week.unjudged} not judged</>}</div> : null;
}

/** Genuine reviews at the bottom of each bar, the filtered ones on top. Tab to it, then the arrow keys move from week to week. */
export default function WeeklyChart({ weeks }: { weeks: Week[] }) {
  const peak = weeks.reduce((a, b) => (b.total > a.total ? b : a));
  const at = weeks.indexOf(peak);
  const starts = new Map(weeks.map((w) => [w.week, w.start]));
  const share = at / Math.max(1, weeks.length - 1);
  return (
    <>
      <div className="chart">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={weeks} margin={{ top: 26, right: 4, bottom: 0, left: 0 }} barCategoryGap="18%" aria-label="Reviews per week. Use the left and right arrow keys to read each week.">
            <CartesianGrid vertical={false} stroke="var(--line)" />
            <XAxis dataKey="week" tickLine={false} axisLine={{ stroke: "var(--ink)", strokeWidth: 1.5 }} tick={{ fill: "var(--ink-2)", fontSize: 13 }} minTickGap={48} interval="preserveStartEnd"
              tickFormatter={(week: string) => date(starts.get(week)!, weeks.length > 26 ? { month: "short", year: "2-digit" } : { month: "short", day: "numeric" })} />
            <YAxis width={28} allowDecimals={false} tickLine={false} axisLine={false} tick={{ fill: "var(--ink-2)", fontSize: 13 }} />
            <Tooltip content={Tip} cursor={{ fill: "var(--action)", fillOpacity: 0.12 }} isAnimationActive={false} />
            <Bar dataKey="genuine" stackId="all" fill="var(--ink)" isAnimationActive={false} />
            <Bar dataKey="unjudged" stackId="all" fill="var(--line-strong)" isAnimationActive={false} />
            <Bar dataKey="filtered" stackId="all" fill="var(--filtered)" radius={[2, 2, 0, 0]} isAnimationActive={false}>
              <LabelList content={({ x, y, width, index }) => index !== at ? null : (
                <text x={Number(x) + Number(width) / 2} y={Number(y) - 8} fontSize={14} fontWeight={700} fill="var(--ink)" stroke="var(--sheet)" strokeWidth={5} paintOrder="stroke" textAnchor={share > 0.7 ? "end" : share < 0.3 ? "start" : "middle"}>{peak.total} in the week of {date(peak.start, { month: "short", day: "numeric" })}</text>
              )} />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
      <table className="sr">
        <caption>Reviews per week</caption>
        <thead><tr><th>Week of</th><th>Genuine</th><th>Filtered out</th><th>Not judged</th></tr></thead>
        <tbody>{weeks.filter((w) => w.total).map((w) => <tr key={w.week}><td>{long(w.start)}</td><td>{w.genuine}</td><td>{w.filtered}</td><td>{w.unjudged}</td></tr>)}</tbody>
      </table>
    </>
  );
}
