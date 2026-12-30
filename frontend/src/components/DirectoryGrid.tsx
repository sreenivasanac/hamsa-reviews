import { ChevronRight, Star } from "lucide-react";
import { useRef } from "react";
import { Link, useSearchParams } from "react-router";
import { type Card, api } from "@/lib/api";
import { DIRECTORY_PAGE, TIERS } from "@/lib/constants";
import { day, gapText } from "@/lib/format";
import { DIRECTORY, readState, type StateOf, writeState } from "@/lib/urlState";
import { useQuery } from "@/lib/useQuery";
import { useTyped } from "@/lib/useTyped";
import { cn } from "@/lib/utils";
import { type Option, Pager, SearchField, Select, Skeleton } from "./ui/bits";
import { Button } from "./ui/button";

type View = StateOf<typeof DIRECTORY>;
const VERDICTS: Option[] = [["", "Any verdict"], ...Object.entries(TIERS).map(([id, t]) => [id, t.label] as const)];
const GAPS: Option[] = [["", "Any gap"], ["0.5", "0.5 or more lower"], ["1", "1.0 or more lower"]];
const SORTS: Option[] = [["recent", "Newest first"], ["gap", "Biggest gap"], ["rating", "Highest rated"], ["name", "Name"]];

/** What the filters ask for, in words, so an empty list explains itself. */
export function emptyTitle({ q, city, category, verdict, gap }: Pick<View, "q" | "city" | "category" | "verdict" | "gap">): string {
  const parts = [q && `match “${q}”`, city && `are in ${city}`, category && `are listed as ${category}`, verdict && `say ${TIERS[verdict as keyof typeof TIERS].label}`, gap && `are ${gap} or more below the listed rating`].filter(Boolean);
  return `No briefs ${parts.join(" and ") || "on this page"}`;
}

export const Tile = ({ card }: { card: Pick<Card, "verdict_tier" | "calibrated_rating"> }) => (
  <span className={cn("tile", TIERS[card.verdict_tier].tone)}>
    {card.verdict_tier === "not_enough_evidence"
      ? <span className="text-center text-[15px]/[1.2] font-bold tracking-normal">No rating</span>
      : <>{card.calibrated_rating.toFixed(1)}<Star size={18} fill="currentColor" aria-hidden /></>}
  </span>
);

const Row = ({ card }: { card: Card }) => {
  const rated = card.verdict_tier !== "not_enough_evidence";
  return (
    <Link className="row" to={`/brief/${card.place_key}`}>
      <Tile card={card} />
      <span><span className="nm">{card.name}</span><br /><span className="sm muted">{[card.category, card.city].filter(Boolean).join(", ")}</span></span>
      <span className="hl c-h">{card.headline_recommendation}</span>
      <span className="c-l"><span className="min-[641px]:sr-only">Listed as </span><b>{card.listed_rating?.toFixed(1) ?? "Not rated"}</b> {rated && gapText(card.inflation_gap) && <><br className="wide" /><small className="sm muted">{gapText(card.inflation_gap)}</small></>}</span>
      <span className="c-date sm">{day(card.generated_at)}</span>
      <span className="go-ic"><ChevronRight size={20} aria-hidden /></span>
    </Link>
  );
};

export function DirectoryGrid() {
  const [params, setParams] = useSearchParams();
  const view = readState(DIRECTORY, params);
  const change = (next: Partial<View>, replace = false) => setParams((p) => writeState(DIRECTORY, p, next), { replace, preventScrollReset: true });
  const { gap, ...rest } = view;
  const found = useQuery(JSON.stringify(view), (signal) => api.directory({ ...rest, min_inflation_gap: gap, page_size: DIRECTORY_PAGE }, signal));
  const [q, setQ] = useTyped(view.q, (text) => change({ q: text }, true));
  const top = useRef<HTMLDivElement>(null);

  const facets = (found.data ?? found.last)?.facets; // of the whole directory, whatever the filters are
  const options = (all: string, names: string[] | undefined, chosen: string): Option[] => [["", all], ...[...new Set([...(names ?? []), ...(chosen ? [chosen] : [])])].map((n) => [n, n] as const)];
  const filtered = !!(view.q || view.city || view.category || view.verdict || view.gap);
  const rows = found.data?.results ?? [];

  return (
    <div className="wrap dir scroll-mt-4 outline-none" id="briefs" ref={top} tabIndex={-1}>
      <h2>Briefs you can read free</h2>
      <div className="filters">
        <SearchField aria-label="Search briefs" placeholder="Search briefs" value={q} maxLength={200} onChange={(e) => setQ(e.target.value)} />
        <Select aria-label="City" options={options("All cities", facets?.cities, view.city)} value={view.city} onChange={(city) => change({ city })} />
        <Select aria-label="Category" options={options("All categories", facets?.categories, view.category)} value={view.category} onChange={(category) => change({ category })} />
        <Select aria-label="Verdict" options={VERDICTS} value={view.verdict} onChange={(verdict) => change({ verdict })} />
        <Select aria-label="Gap to listed rating" options={GAPS} value={view.gap} onChange={(next) => change({ gap: next })} />
        <Select aria-label="Sort" options={SORTS} value={view.sort} onChange={(sort) => change({ sort })} />
      </div>
      <div aria-busy={found.loading}>
        {found.error ? (
          <div className="blank"><h3>The briefs did not load</h3><p>{found.error.message}</p><Button onClick={found.retry}>Try again</Button></div>
        ) : !found.data ? (
          <div className="pt-9">{[1, 2, 3, 4, 5].map((i) => <Skeleton key={i} h={100} mt={8} />)}</div>
        ) : rows.length ? (
          <>
            <div className="dirhead" aria-hidden><span>Our rating</span><span>Business</span><span>Verdict</span><span>Listed</span><span className="c-date">Read on</span></div>
            {rows.map((card) => <Row key={card.place_key} card={card} />)}
            <Pager page={view.page} pages={Math.ceil(found.data.total / DIRECTORY_PAGE)} onPage={(page) => { change({ page }); top.current?.scrollIntoView({ block: "start" }); top.current?.focus({ preventScroll: true }); }} />
          </>
        ) : filtered || view.page > 1 ? (
          <div className="blank"><h3>{emptyTitle(view)}</h3><p>Look the business up above to make one, or clear the filters.</p>
            <Button onClick={() => { setQ(""); change({ q: "", city: "", category: "", verdict: "", gap: "" }); }}>Clear filters</Button></div>
        ) : (
          <div className="blank"><h3>No briefs yet</h3><p>Look up a business above. Once its brief is written, it appears here for everyone.</p></div>
        )}
      </div>
    </div>
  );
}
