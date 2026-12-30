import { RefreshCw, Share2, Star } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { Link, useLocation, useParams, useSearchParams } from "react-router";
import { toast } from "sonner";
import { BriefView } from "@/components/BriefView";
import { EvidenceView } from "@/components/EvidenceView";
import { RefocusPanel } from "@/components/RefocusPanel";
import { Lone, Shell } from "@/components/Shell";
import { FieldError, Note, Skeleton } from "@/components/ui/bits";
import { Button } from "@/components/ui/button";
import { ApiError, type Brief, type Review, api } from "@/lib/api";
import { quotedIds } from "@/lib/brief";
import { APP_NAME, REVIEW_PAGE, RUN_KEPT, SOURCE_SHORT, TIERS } from "@/lib/constants";
import { copyText } from "@/lib/copy";
import { day, number } from "@/lib/format";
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

/** Counts of a private run, which are not stored with it: asked of its own reviews. */
async function runCounts(key: string, job: string, signal: AbortSignal) {
  const [all, filtered] = await Promise.all([null, "filtered"].map((verdict) => api.reviews(key, { job, verdict, page_size: 1 }, signal)));
  return { read: all!.total, filtered: filtered!.total };
}

function Report({ placeKey, job }: { placeKey: string; job: string | null }) {
  const [params] = useSearchParams();
  const location = useLocation();
  const shared = useQuery("public", (signal) => orNull(api.result(placeKey, signal)).then((result) => ({ result })));
  const run = useQuery(job && "run", (signal) => orNull(api.job(job!, signal)).then((found) => ({ found })));
  const counted = useQuery(job && run.data?.found ? "counts" : null, (signal) => runCounts(placeKey, job!, signal));
  // A brief written on this page for this visit: kept here only, so it goes with the page
  const [own, setOwn] = useState<{ brief: Brief; warnings: string[] } | null>(null);
  const [showOwn, setShowOwn] = useState(true);

  const result = shared.data?.result ?? null;
  const live = run.data?.found ?? null;
  const stored = job ? (live?.focused_brief ?? null) : (result?.brief ?? null);
  const brief = own && showOwn ? own.brief : stored;
  const place = (job ? live?.place : null) ?? result?.place;
  const evidence = params.get("tab") === "evidence";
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
      }>{live && live.stage !== "done" ? "It opens here when it is done." : `A private brief can be opened for ${RUN_KEPT} after its run.`}</Lone>
    );
  }
  if (!job && shared.data && !result) return <Missing placeKey={placeKey} />;
  if (!brief || !place) return <Loading evidence={evidence} />;

  const listing = (job ? live!.sources : result!.sources).find((s) => s.rating !== null && s.rating === brief.listed_rating);
  const reads = job ? counted.data : { read: result!.numbers.reviews_total, filtered: result!.numbers.noise_filtered_count };
  const isPrivate = !brief.is_public_brief;
  const at = (tab: "" | "evidence", more: Record<string, string> = {}) => `?${new URLSearchParams({ ...(job ? { job } : {}), ...(tab ? { tab } : {}), ...more })}`;
  const tone = TIERS[brief.verdict_tier].tone;
  const judge = !job && result?.numbers.judge_model;
  const readOn = job ? "" : result!.generated_at;
  const tabs = (
    <nav className="tabs" aria-label="Report">
      <Link to={at("")} aria-current={evidence ? undefined : "page"}>Brief</Link>
      <Link to={at("evidence")} aria-current={evidence ? "page" : undefined}>Evidence</Link>
    </nav>
  );
  const shown = result && !job ? { ...result, brief } : null;
  const warnings = job ? live!.warnings : result!.warnings;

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
                <div><dt>Reviews read</dt><dd>{reads ? number(reads.read) : "…"}</dd></div>
                <div><dt>Filtered out</dt><dd>{reads ? (reads.filtered ? <Link to={at("evidence", { verdict: "filtered" })}>{number(reads.filtered)}</Link> : 0) : "…"}</dd></div>
              </dl>
            </div>
          </div>
        )}
        <div className="under">{!evidence && <Acts placeKey={placeKey} isPrivate={isPrivate} hasPublic={!!result} name={name ?? "This business"} />}{tabs}</div>
      </div>
    }>
      {evidence ? (
        <>
          {!!warnings.length && !params.get("ids") && <div className="wrap"><Note title={warnings[0]!}>{warnings.slice(1).join(" ")} The numbers below use what was read.</Note></div>}
          <EvidenceView placeKey={placeKey} job={job} brief={brief} result={shown} sources={[...new Set((job ? live!.sources : result!.sources).map((s) => s.source))]} />
        </>
      ) : (
        <>
          <PrivateNote brief={brief} warnings={own && showOwn ? own.warnings : warnings} memoryOnly={!!own && showOwn} other={
            own ? <Button onClick={() => setShowOwn((x) => !x)}>{showOwn ? (job ? "Earlier brief" : "Public brief") : "Show it"}</Button> : job && result ? <Link className="btn" to={`/brief/${placeKey}`}>Public brief</Link> : undefined
          } hidden={own && !showOwn ? own.brief : null} />
          <BriefView key={own && showOwn ? "own" : "stored"} brief={brief} reddit={job ? null : result!.reddit} quoted={quoted.data ?? new Map()} genuine={genuine.data?.results ?? null} job={job}
            side={thin ? null : <RefocusPanel placeKey={placeKey} job={job} hasPublic={!!result} onBrief={(written, notes) => { setOwn({ brief: written, warnings: notes }); setShowOwn(true); window.scrollTo(0, 0); }} />} />
        </>
      )}
    </Shell>
  );
}

function Acts({ placeKey, isPrivate, hasPublic, name }: { placeKey: string; isPrivate: boolean; hasPublic: boolean; name: string }) {
  const { start, busy, error } = useStartRun();
  const again = placeRequestFor(placeKey);
  const share = async () => {
    // Always the public address: a private brief's own one would hand its run to whoever gets it
    const url = `${window.location.origin}/brief/${placeKey}`;
    if (navigator.share && matchMedia("(pointer: coarse)").matches) {
      await navigator.share({ title: `${name} | ${APP_NAME}`, url }).catch(() => undefined); // closing the share sheet is not a failure
    } else if (await copyText(url)) toast.success(isPrivate ? "Link to the public brief copied" : "Link copied");
    else toast.error("The link could not be copied. Copy it from the address bar.");
  };
  return (
    <div className="acts">
      {(!isPrivate || hasPublic) && <Button onClick={share}><Share2 size={18} aria-hidden />Share</Button>}
      {again ? <Button disabled={busy} onClick={() => start(again)}><RefreshCw size={18} className={busy ? "spin" : undefined} aria-hidden />Run again</Button> : <Link className="btn" to="/"><RefreshCw size={18} aria-hidden />Run again</Link>}
      {error && <FieldError>{error.message}</FieldError>}
    </div>
  );
}

function PrivateNote({ brief, warnings, memoryOnly, other, hidden }: { brief: Brief; warnings: string[]; memoryOnly: boolean; other: ReactNode; hidden: Brief | null }) {
  if (hidden) return <div className="wrap"><Note tone="blue" title="Your own brief is still here." action={other}>Written for “{hidden.visit_purpose}”.</Note></div>;
  if (brief.is_public_brief) return null;
  if (!brief.visit_purpose) return <div className="wrap"><Note title="This brief is incomplete, so only you can see it." action={other}>{warnings.join(" ")}</Note></div>;
  return (
    <div className="wrap">
      <Note tone="blue" title={memoryOnly ? "Private to this page." : "Private to this session."} action={other}>
        Written for “{brief.visit_purpose}”. {memoryOnly ? "It is gone when you close or reload this page." : `It is gone ${RUN_KEPT} after the run.`} {warnings.join(" ")}
      </Note>
    </div>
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
