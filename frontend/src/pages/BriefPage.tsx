import { RefreshCw, Share2, Star } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Link, useLocation, useParams, useSearchParams } from "react-router";
import { toast } from "sonner";
import { BriefView } from "@/components/BriefView";
import { EvidenceView } from "@/components/EvidenceView";
import { type Asked, RefocusPanel } from "@/components/RefocusPanel";
import { Lone, Shell } from "@/components/Shell";
import { FieldError, Note, Skeleton } from "@/components/ui/bits";
import { Button } from "@/components/ui/button";
import { ApiError, type Brief, type Review, api } from "@/lib/api";
import { quotedIds } from "@/lib/brief";
import { APP_NAME, REVIEW_PAGE, RUN_KEPT, SOURCE_SHORT, TIERS } from "@/lib/constants";
import { copyText } from "@/lib/copy";
import { day, number } from "@/lib/format";
import { earlierCheck, openChecks, rememberCheck } from "@/lib/receipts";
import { placeRequestFor } from "@/lib/urlState";
import { useQuery } from "@/lib/useQuery";
import { useStartRun } from "@/lib/useStartRun";

export function BriefPage() {
  const { placeKey } = useParams();
  const job = useSearchParams()[0].get("job");
  return <Report key={`${placeKey} ${job}`} placeKey={placeKey!} job={job} />;
}

const orNull = <T,>(found: Promise<T>) => found.catch((e) => {
  if (e instanceof ApiError && e.status === 404) return null;
  throw e;
});

function Report({ placeKey, job }: { placeKey: string; job: string | null }) {
  const [params] = useSearchParams();
  const location = useLocation();
  const shared = useQuery("public", (signal) => orNull(api.result(placeKey, signal)).then((result) => ({ result })));
  const run = useQuery(job && "run", (signal) => orNull(api.job(job!, signal)).then((found) => ({ found })));
  // A brief written on this page for this visit: kept here only, so it goes with the page
  const [own, setOwn] = useState<{ n: number; brief: Brief; warnings: string[] } | null>(null);
  const [showOwn, setShowOwn] = useState(true);
  const [runNotes] = useState(() => (location.state as { notes?: string[] } | null)?.notes ?? []); // from the run that just ended in this tab
  // Kept here and not in the Brief tab, which goes away while its evidence is read
  const [asked, setAsked] = useState<Asked | null>(null);
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set());

  const result = shared.data?.result ?? null;
  const live = run.data?.found ?? null;
  const stored = job ? (live?.focused_brief ?? null) : (result?.brief ?? null);
  const brief = own && showOwn ? own.brief : stored;
  const place = (job ? live?.place : null) ?? result?.place;
  const evidence = params.get("tab") === "evidence";
  const onEvidence = useRef(evidence);
  useEffect(() => { onEvidence.current = evidence; }, [evidence]);
  const ask = async (wanted: Omit<Asked, "refusal">, key: string) => {
    setAsked({ ...wanted, refusal: null });
    try {
      const { focused_brief, warnings } = await api.refocus(placeKey, { ...(job ? { job } : {}), visit_purpose: wanted.purpose, verdict_provider: wanted.writer, keys: { [wanted.writer]: key } });
      setAsked(null);
      setOwn((last) => ({ n: (last?.n ?? 0) + 1, brief: focused_brief, warnings }));
      setShowOwn(true);
      if (onEvidence.current) toast.success("The brief for your visit is ready on the Brief tab");
      else window.scrollTo(0, 0);
    } catch (problem) {
      setAsked({ ...wanted, refusal: problem instanceof ApiError ? problem.message : "Something went wrong. Try again." });
    }
  };
  const whose = own && showOwn ? `own-${own.n}` : "stored";
  const ticks = {
    has: (question: string) => ticked.has(`${whose} ${question}`),
    set: (question: string, on: boolean) => setTicked((now) => { const next = new Set(now); if (on) next.add(`${whose} ${question}`); else next.delete(`${whose} ${question}`); return next; }),
  };
  const quoted = useQuery(brief ? JSON.stringify(quotedIds(brief)) : null, async (signal) => {
    const ids = quotedIds(brief!);
    const found = ids.length ? await api.reviews(placeKey, { ids: ids.join(), page_size: ids.length, job }, signal) : { results: [] };
    return new Map<string, Review>(found.results.map((r) => [r.id, r]));
  });
  const thin = brief?.verdict_tier === "not_enough_evidence";
  const genuine = useQuery(thin ? "genuine" : null, (signal) => api.reviews(placeKey, { verdict: "genuine", page_size: REVIEW_PAGE, job }, signal));

  const name = place?.name;
  const headline = brief && TIERS[brief.verdict_tier].label;
  useEffect(() => {
    if (name && headline) document.title = `${name}: ${headline} | ${APP_NAME}`;
  }, [name, headline]);

  // Coming back from a claim's reviews lands on that claim again
  const claim = (location.state as { claim?: string } | null)?.claim;
  useEffect(() => {
    const line = !evidence && claim ? document.getElementById(claim) : null;
    line?.scrollIntoView({ block: "center" });
    line?.focus({ preventScroll: true });
  }, [evidence, claim]);

  const failed = job ? run : shared;
  if (failed.error) return <Lone title="This brief did not load" actions={<><Button variant="main" onClick={failed.retry}>Try again</Button><Link className="btn" to="/">Browse briefs</Link></>}>{failed.error.message}</Lone>;
  if (job && run.data && !stored) {
    return (
      <Lone title={live && live.stage !== "done" ? "This brief is still being written" : "This run has expired"} actions={
        <>{live && live.stage !== "done" ? <Link className="btn main" to={`/run/${job}`}>See its progress</Link> : result && <Link className="btn main" to={`/brief/${placeKey}`}>Open the public brief</Link>}<Link className="btn" to="/">Browse briefs</Link></>
      }>{live && live.stage !== "done" ? "It opens here when it is done." : `This brief could be opened for ${RUN_KEPT} after its run.`}</Lone>
    );
  }
  if (!job && shared.data && !result) return <Missing placeKey={placeKey} />;
  const report = job ? live?.focused_report : result;
  if (!brief || !place || !report) return <Loading evidence={evidence} />;

  const listing = report.sources.find((s) => s.rating !== null && s.rating === brief.listed_rating);
  const { read_total: read, filtered_total: filtered, judge_model: judge } = report.numbers;
  const isPrivate = !brief.is_public_brief;
  const at = (tab: "" | "evidence", more: Record<string, string> = {}) => `?${new URLSearchParams({ ...(job ? { job } : {}), ...(tab ? { tab } : {}), ...more })}`;
  const tone = TIERS[brief.verdict_tier].tone;
  const readOn = job ? "" : result!.generated_at;
  const tabs = (
    <nav className="tabs" aria-label="Report">
      <Link to={at("")} aria-current={evidence ? undefined : "page"}>Brief</Link>
      <Link to={at("evidence")} aria-current={evidence ? "page" : undefined}>Evidence</Link>
    </nav>
  );
  const coverage = report.warnings; // what the reviews were read without: the same for every brief written from them
  const warnings = own && showOwn ? [...coverage, ...own.warnings] : job ? live!.warnings : [...coverage, ...runNotes];
  const check = live ? earlierCheck(live) : openChecks.get(placeKey);

  return (
    <Shell tone={tone} foot={<>{readOn && `Read ${day(readOn)}. `}{judge ? `Judged by ${judge}, written by ${brief.verdict_model}.` : `Written by ${brief.verdict_model}.`}</>} band={
      <div className="wrap">
        {evidence ? (
          <div className="compact"><div><p className="biz">{name}</p><h1>{headline}</h1></div>{!thin && <p className="small"><span className="sr">Calibrated rating </span>{brief.calibrated_rating.toFixed(1)}<Star size={26} fill="currentColor" className="ic" aria-hidden /></p>}</div>
        ) : (
          <div className="placard">
            <div>
              <p className="biz">{name}</p>
              <p className="biz-meta">{[place.category, place.address ?? place.city].filter(Boolean).join(", ")}</p>
              <h1>{brief.headline_recommendation}</h1>
              <p className="sum">{brief.summary}</p>
            </div>
            <div className={thin ? "rate nr" : "rate"}>
              {!thin && <p className="big"><span className="sr">Calibrated rating </span>{brief.calibrated_rating.toFixed(1)}<Star size={44} fill="currentColor" className="ic" aria-hidden /></p>}
              <dl>
                {brief.listed_rating !== null && <div><dt>Listed{listing && ` on ${SOURCE_SHORT[listing.source]}`}</dt><dd>{brief.listed_rating.toFixed(1)}</dd></div>}
                <div><dt>Reviews read</dt><dd>{number(read)}</dd></div>
                <div><dt>Filtered out</dt><dd>{filtered ? <Link to={at("evidence", { verdict: "filtered" })}>{number(filtered)}</Link> : 0}</dd></div>
              </dl>
            </div>
          </div>
        )}
        <div className="under">{!evidence && <Acts placeKey={placeKey} isPrivate={isPrivate} hasPublic={!!result} name={name ?? "This business"} onAgain={() => { if (live) rememberCheck(live); }} />}{tabs}</div>
      </div>
    }>
      {evidence ? (
        <>
          {!!coverage.length && !params.get("ids") && <div className="wrap"><Note title={coverage[0]!}>{coverage.slice(1).join(" ")} The numbers below use what was read.</Note></div>}
          <EvidenceView placeKey={placeKey} job={job} brief={brief} report={report} />
        </>
      ) : (
        <>
          <Notes brief={brief} warnings={warnings} memoryOnly={!!own && showOwn} other={
            own ? <Button onClick={() => setShowOwn((x) => !x)}>{showOwn ? (job ? "Earlier brief" : "Public brief") : "Show it"}</Button> : job && result ? <Link className="btn" to={`/brief/${placeKey}`}>Public brief</Link> : undefined
          } hidden={own && !showOwn ? own.brief : null} />
          {check && <div className="wrap"><Note tone="blue" title="Your Pangram check is still open.">{check.status === "unavailable"
            ? "The last key could not open it: it belongs to another account, or has expired. Run again with the key that started it, or choose a new check there."
            : "Run again with the same key to collect it. It is not billed twice."}</Note></div>}
          <BriefView key={whose} brief={brief} reddit={report.reddit} ticks={ticks} quoted={quoted.data ?? new Map()} genuine={genuine.data?.results ?? null} job={job}
            side={thin ? null : <RefocusPanel placeKey={placeKey} job={job} hasPublic={!!result} asked={asked} onAsk={ask} onForget={() => setAsked(null)} />} />
        </>
      )}
    </Shell>
  );
}

/** `onAgain` is called before another run is started: that one is a new job, and knows only what this tab remembers. */
function Acts({ placeKey, isPrivate, hasPublic, name, onAgain }: { placeKey: string; isPrivate: boolean; hasPublic: boolean; name: string; onAgain: () => void }) {
  const { start, busy, error } = useStartRun();
  const [byHand, setByHand] = useState<string | null>(null); // the address to copy when the browser will not do it
  const again = placeRequestFor(placeKey);
  const share = async () => {
    // Always the public address: a private brief's own one would hand its run to whoever gets it
    const url = `${window.location.origin}/brief/${placeKey}`;
    if (navigator.share && matchMedia("(pointer: coarse)").matches) {
      await navigator.share({ title: `${name} | ${APP_NAME}`, url }).catch(() => undefined); // closing the share sheet is not a failure
    } else if (await copyText(url)) toast.success(isPrivate ? "Link to the public brief copied" : "Link copied");
    else setByHand(url);
  };
  return (
    <div className="acts">
      {(!isPrivate || hasPublic) && <Button onClick={share}><Share2 size={18} aria-hidden />{isPrivate ? "Share public brief" : "Share"}</Button>}
      {byHand && <label className="byhand">Copy this link<input className="in" readOnly autoFocus value={byHand} onFocus={(e) => e.target.select()} /></label>}
      {again ? <Button disabled={busy} onClick={() => { onAgain(); void start(again); }}><RefreshCw size={18} className={busy ? "spin" : undefined} aria-hidden />Run again</Button> : <Link className="btn" to="/" onClick={onAgain}><RefreshCw size={18} aria-hidden />Run again</Link>}
      {error && <FieldError>{error.message}</FieldError>}
    </div>
  );
}

/** What stands above a brief: who can see it, and what it was written without. */
function Notes({ brief, warnings, memoryOnly, other, hidden }: { brief: Brief; warnings: string[]; memoryOnly: boolean; other: ReactNode; hidden: Brief | null }) {
  const linked = `Anyone with this page’s link can open it until ${RUN_KEPT} after the run.`;
  return (
    <>
      {hidden && <div className="wrap"><Note tone="blue" title="Your own brief is still here." action={other}>Written for “{hidden.visit_purpose}”.</Note></div>}
      {brief.is_public_brief ? !!warnings.length && <div className="wrap"><Note title={warnings[0]!}>{warnings.slice(1).join(" ")}</Note></div>
        : !brief.visit_purpose ? <div className="wrap"><Note title="This brief is incomplete, so it was not published." action={other}>{linked} {warnings.join(" ")}</Note></div>
        : <div className="wrap"><Note tone="blue" title={memoryOnly ? "Private to this page." : "Not published."} action={other}>Written for “{brief.visit_purpose}”. {memoryOnly ? "It is gone when you close or reload this page." : linked} {warnings.join(" ")}</Note></div>}
    </>
  );
}

function Missing({ placeKey }: { placeKey: string }) {
  const { start, busy, error } = useStartRun();
  const request = placeRequestFor(placeKey);
  useEffect(() => { document.title = `No brief yet | ${APP_NAME}`; }, []);
  return (
    <Lone title="No brief for this business yet" actions={
      <>
        {request ? <Button variant="main" disabled={busy} onClick={() => start(request)}>Analyze this business</Button> : <Link className="btn main" to="/">Look up a business</Link>}
        <Link className="btn" to="/#briefs">Browse briefs</Link>
        {error && <FieldError>{error.message}</FieldError>}
      </>
    }>Look it up to see the price and what will be read. Nothing is charged until you press Run.</Lone>
  );
}

const Lines = () => <section className="sheet"><Skeleton h={28} w="55%" />{[1, 2, 3, 4].map((i) => <div key={i}><Skeleton h={20} w="80%" mt={34} /><Skeleton h={16} w="96%" mt={12} /><Skeleton h={16} w="60%" mt={8} /></div>)}</section>;

const Loading = ({ evidence }: { evidence: boolean }) => (
  <Shell band={
    <div className="wrap" aria-busy>
      {evidence ? <div className="compact"><div><Skeleton h={26} w={220} /><Skeleton h={38} w={300} mt={6} /></div></div> : (
        <div className="placard"><div><Skeleton h={26} w={240} /><Skeleton h={18} w={300} mt={8} /><Skeleton h={64} w="82%" mt={24} /><Skeleton h={18} w="92%" mt={26} /><Skeleton h={18} w="70%" mt={10} /></div><div><Skeleton h={100} w={200} /></div></div>
      )}
      <div className="under"><div className="tabs"><Skeleton h={40} w={200} /></div></div>
    </div>
  }><div className="wrap"><p className="sr" role="status">Loading the brief</p><div className="two"><Lines /><Lines /></div></div></Shell>
);
