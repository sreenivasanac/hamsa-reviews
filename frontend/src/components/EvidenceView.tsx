import { ArrowLeft, SlidersHorizontal, Star } from "lucide-react";
import { Suspense, lazy, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { type Brief, type Result, type Source, api } from "@/lib/api";
import { claimFor } from "@/lib/brief";
import { REVIEW_LABELS, REVIEW_PAGE, SOURCES, SOURCE_SHORT } from "@/lib/constants";
import { count, list, number, percent } from "@/lib/format";
import { EVIDENCE, readState, type StateOf, writeState } from "@/lib/urlState";
import { useQuery } from "@/lib/useQuery";
import { weeksOf } from "@/lib/weeks";
import { ReviewCard } from "./ReviewCard";
import { ReviewerDrawer } from "./ReviewerDrawer";
import { type Option, Pager, SearchField, Select, Skeleton } from "./ui/bits";
import { Button } from "./ui/button";
import { Dialog, DialogClose, DialogTitle } from "./ui/dialog";

const WeeklyChart = lazy(() => import("./WeeklyChart"));
type View = StateOf<typeof EVIDENCE>;
const VERDICTS: Option[] = [["genuine", "Genuine"], ["filtered", "Filtered out"], ["all", "All reviews"], ...Object.entries(REVIEW_LABELS)];
const STARS: Option[] = [["", "All stars"], ...["5", "4", "3", "2", "1"].map((n) => [n, count(Number(n), "star")] as const)];
const SORTS: Option[] = [["newest", "Newest first"], ["oldest", "Oldest first"], ["stars_low", "Lowest stars first"], ["stars_high", "Highest stars first"], ["problem", "Clearest problems first"], ["weight", "Most trusted first"]];
const NO_FILTERS: Partial<View> = { q: "", verdict: "genuine", source: "", stars: "", has_photos: "", fetch_bucket: "" };

function StarSplit({ result }: { result: Result }) {
  const { all, genuine } = result.evidence.star_distribution;
  const sum = (x: typeof all) => Object.values(x).reduce((a, b) => a + b, 0) || 1;
  const rows = (["5", "4", "3", "2", "1"] as const).map((n) => ({ n, all: all[n] / sum(all), genuine: genuine[n] / sum(genuine) }));
  const bar = (share: number, colour: string, what: string) => <span><i style={{ width: `${share * 82}%`, background: colour }} /><span className="sr">{what} </span>{percent(share)}</span>;
  return (
    <section className="sheet">
      <h2>Stars, before and after</h2>
      <div className="legend" aria-hidden><span><i className="bg-filtered" />All read</span><span><i className="bg-ink" />Genuine</span></div>
      <div className="dist">{rows.map((r) => <div className="r" key={r.n}><span className="l">{r.n}<Star size={14} fill="currentColor" aria-label="stars" /></span><div className="p">{bar(r.all, "var(--filtered)", "All read:")}{bar(r.genuine, "var(--ink)", "Genuine:")}</div></div>)}</div>
    </section>
  );
}

function RatingTable({ result }: { result: Result }) {
  const { numbers: n, brief, evidence: { rating_transparency: t, star_distribution: stars } } = result;
  const listed = result.sources.find((s) => s.rating === n.listed_rating) ?? result.sources[0];
  const sites = Object.entries(t.per_source) as [Source, NonNullable<(typeof t.per_source)[Source]>][];
  const rows: [string, number | null, number | null][] = [
    [`Listed on ${listed ? SOURCE_SHORT[listed.source] : "the site"}`, listed?.reviews ?? null, n.listed_rating], ["Everything read", n.reviews_total, t.all_reviews], ["Weighted by trust", n.reviews_total - n.unscored_count, t.weighted],
    ["Genuine only", n.genuine_count, t.genuine_only], ["Genuine, without 4 stars", n.genuine_count - stars.genuine["4"], t.genuine_without_4_star], ["Genuine with photos", t.photo_backed_count ?? null, t.photo_backed_genuine],
    ...(sites.length > 1 ? sites.map(([s, x]): [string, number, number | null] => [`Genuine on ${SOURCE_SHORT[s]}`, x.genuine, x.genuine_only]) : []),
  ];
  const rated = brief.verdict_tier !== "not_enough_evidence";
  const scale = (rating: number) => <div className="scale"><i style={{ left: `${((rating - 1) / 4) * 100}%` }} /></div>;
  return (
    <section className="sheet">
      <h2>{rated && n.listed_rating !== null && n.listed_rating.toFixed(1) !== brief.calibrated_rating.toFixed(1) ? `How ${n.listed_rating.toFixed(1)} becomes ${brief.calibrated_rating.toFixed(1)}` : "The averages behind it"}</h2>
      <table className="brk">
        <thead><tr><th>Average of</th><th className="sc"><span className="sr">On a 1 to 5 scale</span></th><th className="c">Reviews</th><th className="n">Stars</th></tr></thead>
        <tbody>
          {rows.filter(([, , rating]) => rating !== null).map(([what, reviews, rating]) => <tr key={what}><td>{what}</td><td className="sc">{scale(rating!)}</td><td className="c">{reviews !== null && number(reviews)}</td><td className="n">{rating}</td></tr>)}
          {rated && <tr className="final"><td>Calibrated</td><td className="sc">{scale(brief.calibrated_rating)}</td><td className="c" /><td className="n">{brief.calibrated_rating.toFixed(1)}</td></tr>}
        </tbody>
      </table>
    </section>
  );
}

function WhyRating({ result }: { result: Result }) {
  const { brief, numbers, evidence: { forensics_summary: f, rating_transparency: t } } = result;
  const facts = ([
    [f.batch_10min_reviews, "posted within 10 minutes of another"], [f.four_star_share == null ? undefined : percent(f.four_star_share), "gave 4 stars"],
    [numbers.verdict_counts.staff_solicited, "read as asked for by staff"], [numbers.verdict_counts.empty, "had no text at all"], [numbers.verdict_counts.ai_generated, "read as written by AI"],
  ] as const).filter(([value]) => value !== undefined && value !== 0).slice(0, 4);
  const shared = (f.co_reviewed_businesses ?? []).slice(0, 3).map((x) => x.place);
  return (
    <section className="sheet">
      <h2>{t.genuine_only !== null && brief.calibrated_rating < t.genuine_only && t.genuine_only < (numbers.listed_rating ?? 0) ? "Why it is lower still" : "Why this rating"}</h2>
      <p className="mt-3">{brief.calibrated_rating_reason}</p>
      {!!facts.length && <dl className="fx mt-6 !grid-cols-2">{facts.map(([value, what]) => <div key={what} className="flex flex-col-reverse justify-end"><dt>{what}</dt><dd>{typeof value === "number" ? number(value) : value}</dd></div>)}</dl>}
      {!!shared.length && <p className="sm muted mt-5">Several of these reviewers also reviewed {list(shared)}.</p>}
    </section>
  );
}

function Charts({ result }: { result: Result }) {
  const weeks = weeksOf(result.evidence.timeline_weekly);
  const usual = result.evidence.forensics_summary.sources?.google?.typical_week_count;
  return (
    <>
      <div className="charts">
        <section className="sheet">
          <h2>Reviews per week</h2>
          <div className="legend" aria-hidden><span><i className="bg-ink" />Genuine</span><span><i className="bg-filtered" />Filtered out</span></div>
          {weeks.length ? <Suspense fallback={<div className="chart"><Skeleton h={210} /></div>}><WeeklyChart weeks={weeks} /></Suspense> : <p className="mt-4">No review came with a date.</p>}
          {!!usual && <p className="sm mt-3.5">A usual week brings {count(usual, "Google review")}.</p>}
        </section>
        <StarSplit result={result} />
      </div>
      <div className="charts"><RatingTable result={result} /><WhyRating result={result} /></div>
    </>
  );
}

/** What was looked for, in words: "No genuine 2 star reviews mention “loaner”". */
export function noReviewsTitle(v: Pick<View, "verdict" | "stars" | "source" | "q">): string {
  const kind = v.verdict === "genuine" ? "genuine" : v.verdict === "filtered" ? "filtered out" : v.verdict === "all" ? "" : `“${REVIEW_LABELS[v.verdict as keyof typeof REVIEW_LABELS]}”`;
  return ["No", kind, v.stars && `${v.stars} star`, v.source && SOURCES[v.source as Source], v.q ? `reviews mention “${v.q}”` : "reviews match these filters"].filter(Boolean).join(" ");
}

/** The same controls sit in a row on wide screens and in a sheet on phones. */
function filterControls(view: View, change: (next: Partial<View>) => void, sources: Source[]) {
  const site: Option[] = [["", "All sites"], ...sources.map((s) => [s, SOURCES[s]] as const)];
  const fields = [["Judged", "verdict", VERDICTS], ["Site", "source", site], ["Stars", "stars", STARS], ["Sort", "sort", SORTS]] as const;
  return {
    selects: fields.map(([label, name, options]) => ({ label, control: (props: { id?: string; className?: string; "aria-label"?: string }) => <Select {...props} options={options} value={view[name]} onChange={(value) => change({ [name]: value })} /> })),
    toggles: <>
      <label className="tog"><input type="checkbox" checked={view.has_photos === "true"} onChange={(e) => change({ has_photos: e.target.checked ? "true" : "" })} />With photos</label>
      <label className="tog"><input type="checkbox" checked={view.fetch_bucket === "low_star"} onChange={(e) => change({ fetch_bucket: e.target.checked ? "low_star" : "" })} />Only the lowest-rated sample</label>
    </>,
  };
}

function Reviews({ placeKey, job, brief, sources }: { placeKey: string; job: string | null; brief: Brief; sources: Source[] }) {
  const [params, setParams] = useSearchParams();
  const view = readState(EVIDENCE, params);
  const change = (next: Partial<View>, replace = false) => setParams((p) => writeState(EVIDENCE, p, next), { replace, preventScrollReset: true });
  const cited = !!view.ids;
  const { ids, page, sort, ...filters } = view;
  // A claim's own reviews are all shown, whatever the filters were
  const asked = cited ? { ids } : { ...filters, verdict: filters.verdict === "all" ? "" : filters.verdict };
  const found = useQuery(JSON.stringify([placeKey, job, asked, page, sort]), (signal) => api.reviews(placeKey, { ...asked, sort, page, page_size: REVIEW_PAGE, job }, signal));
  const [q, setQ] = useState(view.q);
  const [sheet, setSheet] = useState(false);
  const [who, setWho] = useState<{ id: string; name: string } | null>(null);
  const top = useRef<HTMLElement>(null);
  const claim = cited ? claimFor(brief, ids) : undefined;

  useEffect(() => setQ(view.q), [view.q]);
  useEffect(() => {
    if (q === view.q) return;
    const timer = setTimeout(() => change({ q }, true), 300);
    return () => clearTimeout(timer);
  }, [q]); // eslint-disable-line react-hooks/exhaustive-deps
  const wasCited = useRef(false);
  useEffect(() => {
    if (!cited && !wasCited.current) return;
    wasCited.current = cited;
    top.current?.scrollIntoView({ block: "start" });
    top.current?.focus({ preventScroll: true });
  }, [cited, ids]);

  const { selects, toggles } = filterControls(view, change, sources);
  const total = found.data?.total ?? 0;
  const back = new URLSearchParams(job ? { job } : {}).toString();
  return (
    <section className="sheet scroll-mt-4 outline-none" id="reviews" ref={top} tabIndex={-1} aria-label="Reviews">
      <h2>Reviews</h2>
      {cited ? (
        <div className="cited">
          <p>{found.data ? <><b>{count(total, "review")}</b> behind {claim ? `“${claim.text}”` : "this claim"}</> : "Loading the reviews behind this claim"}</p>
          <div className="flex flex-wrap gap-2">
            <Link className="btn" to={{ search: back }} state={{ claim: claim?.id }}><ArrowLeft size={18} aria-hidden />Back to brief</Link>
            <Button onClick={() => change({ ids: "" })}>Show all reviews</Button>
          </div>
        </div>
      ) : (
        <div className="rf">
          <SearchField aria-label="Search reviews" placeholder="Search reviews" value={q} maxLength={200} onChange={(e) => setQ(e.target.value)} />
          {selects.map(({ label, control }) => <span key={label} className="hide-n">{control({ "aria-label": label })}</span>)}
          <Button className="fbtn" onClick={() => setSheet(true)}><SlidersHorizontal size={18} aria-hidden />Filter</Button>
          <div className="togs hide-n">{toggles}</div>
        </div>
      )}
      <div aria-busy={found.loading}>
        {found.error ? (
          <div className="blank !mt-0 !px-0 !pt-10 !pb-4"><h3>The reviews did not load</h3><p>The rest of this page is fine. {found.error.message}</p><Button onClick={found.retry}>Try again</Button></div>
        ) : !found.data ? (
          <div>{[1, 2, 3, 4].map((i) => <div key={i} className="mt-8"><Skeleton h={18} w="90%" /><Skeleton h={18} w="65%" mt={10} /></div>)}</div>
        ) : found.data.results.length ? (
          <>
            <ul>{found.data.results.map((r) => <ReviewCard key={r.id} review={r} job={job} onReviewer={(id, name) => setWho({ id, name })} />)}</ul>
            <Pager page={page} pages={Math.ceil(total / REVIEW_PAGE)} onPage={(next) => { change({ page: next }); top.current?.scrollIntoView({ block: "start" }); top.current?.focus({ preventScroll: true }); }} />
          </>
        ) : (
          <div className="blank !mt-0 !px-0 !pt-10 !pb-4"><h3>{cited ? "These reviews are no longer stored" : noReviewsTitle(view)}</h3><p>{cited ? "A newer run of this business replaced them." : "Try fewer filters."}</p>
            {!cited && <Button onClick={() => { setQ(""); change(NO_FILTERS); }}>Clear filters</Button>}</div>
        )}
      </div>
      <Dialog kind="msheet" open={sheet} onClose={() => setSheet(false)}>
        <div className="head"><DialogTitle>Filter reviews</DialogTitle><DialogClose /></div>
        {selects.map(({ label, control }) => <div className="field" key={label}><label htmlFor={`sheet-${label}`}>{label}</label>{control({ id: `sheet-${label}` })}</div>)}
        <div className="grid">{toggles}</div>
        <Button variant="main" onClick={() => setSheet(false)}>{found.loading ? "Show reviews" : `Show ${count(total, "review")}`}</Button>
        <Button variant="plain" onClick={() => { setQ(""); change({ ...NO_FILTERS, sort: "newest" }); }}>Clear filters</Button>
      </Dialog>
      <ReviewerDrawer who={who} onClose={() => setWho(null)} />
    </section>
  );
}

/** `result` is null for a private run: its reviews are kept for the visitor, its charts are not. */
export function EvidenceView({ placeKey, job, brief, result, sources }: { placeKey: string; job: string | null; brief: Brief; result: Result | null; sources: Source[] }) {
  const cited = !!useSearchParams()[0].get("ids"); // a claim's reviews stand alone
  return (
    <div className="wrap stack !gap-6">
      {cited ? null : result ? <Charts result={result} /> : <p className="muted">These are the reviews your private run read. Charts and averages are only made for public briefs.</p>}
      <Reviews placeKey={placeKey} job={job} brief={brief} sources={sources} />
    </div>
  );
}
