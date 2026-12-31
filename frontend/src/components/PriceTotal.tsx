import type { Estimate, VerdictProvider } from "@/lib/api";
import { duration, money } from "@/lib/format";

/** The total and its maximum. Both are estimates: a provider's own reasoning can go past them. */
export const PriceTotal = ({ price }: { price: Estimate }) => (
  <div className="tot"><span>About {money(price.total_usd)}</span><span className="sm self-center font-semibold">Estimated maximum {money(price.max_total_usd)}</span></div>
);

/** What a visitor should know before paying, the same for a run and for one more brief. */
export const PriceNote = ({ price, writer }: { price: Estimate; writer: VerdictProvider }) => (
  <p className="sm">Billed by the providers to your own keys. Takes {duration(price.seconds)}. The maximum allows for the brief being asked for twice.{writer === "grok" && " Grok’s own reasoning has no limit, so a rare long answer can pass it."}</p>
);
