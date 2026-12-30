import { Info, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { Review } from "@/lib/api";
import { REVIEW_LABELS, SOURCE_SHORT } from "@/lib/constants";
import { count, day, number, percent } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Lightbox, PhotoThumb } from "./PhotoStrip";
import { Stars } from "./ui/bits";
import { Button } from "./ui/button";

/** The plain facts the model was given beside its own scores. */
export function factsAbout(r: Review): string[] {
  const f = r.forensics ?? {};
  const week = f.week_review_count ?? 0, usual = f.typical_week_count ?? null, close = f.reviews_within_10min ?? 0;
  return [
    r.fetch_bucket === "low_star" && "Read to look for problems, so the averages and the rating leave it out",
    r.author?.reviews === 1 && "Only review on this account",
    usual !== null && week > usual && `${count(week, "review")} arrived that week; ${number(usual)} is usual`,
    close > 0 && `${count(close, "other review")} came within 10 minutes`,
    r.pangram?.fraction_ai != null && `Pangram reads ${percent(r.pangram.fraction_ai)} of the text as AI-written`,
    r.pangram?.short_text_caveat,
  ].filter((x): x is string => !!x);
}

/** `pinned`: opened by a click or the keyboard, so the reader's focus moves in. Under the mouse it only shows. */
function Why({ review: r, id, pinned, onClose, onHover }: { review: Review; id: string; pinned: boolean; onClose: () => void; onHover: (e: React.PointerEvent) => void }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { if (pinned) box.current?.focus(); }, [pinned]);
  const s = r.scores;
  const seen = s && ([
    ["A real visit", s.genuine], ["Specific details", s.specifics], ["Good and bad points", s.balanced], ["Reports a problem", s.reports_problem], ["Credible account", s.reviewer_credible],
    ["Asked for", s.solicited], ["Written by AI", s.ai_written], ["Part of a surge", s.surge], ["Photos of a visit", s.photo_matches_visit], ["Model trust weight", s.weight],
  ] as const).filter((x): x is [typeof x[0], number] => x[1] != null);
  const facts = factsAbout(r);
  return (
    <div className="why" id={id} role="group" aria-label="Why this label" tabIndex={-1} ref={box} onPointerEnter={onHover} onPointerLeave={onHover}>
      <div className="head"><h3>{REVIEW_LABELS[r.verdict]}</h3><Button variant="icon" className="-m-2.5" aria-label="Close" onClick={onClose}><X size={18} aria-hidden /></Button></div>
      {!s ? <p className="sm">The model gave no answer for this review, so it is not counted as genuine.</p> : (
        <>
          <p className="sm">{s.confidence === null ? "What the model saw:" : `The model is ${percent(s.confidence)} sure of this label. What it saw:`}</p>
          {seen!.map(([label, value]) => <div className="m" key={label}><span>{label}</span><span className="bar" aria-hidden><i style={{ width: percent(value) }} /></span><b>{percent(value)}</b></div>)}
        </>
      )}
      {!!facts.length && <ul>{facts.map((f) => <li key={f}>{f}</li>)}</ul>}
    </div>
  );
}

const LONG = 900;
const HOVER_MS = { pointerenter: 120, pointerleave: 250 }; // long enough to pass over a label, and to reach the box it opens

export function ReviewCard({ review: r, job, onReviewer }: { review: Review; job: string | null; onReviewer?: (id: string, name: string) => void }) {
  const [why, setWhy] = useState<"hover" | "pinned" | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const [photo, setPhoto] = useState<number | null>(null);
  const [whole, setWhole] = useState(false);
  const tag = useRef<HTMLButtonElement>(null);
  const photos = (r.photos ?? []).flatMap((p) => (p.photo_id ? [{ photo_id: p.photo_id, review: r }] : []));
  const name = r.author?.name ?? "Unnamed reviewer";
  const text = r.text?.trim() ?? "";
  const cut = text.length > LONG && !whole;
  const whyId = `why-${r.id}`;
  const close = () => { clearTimeout(timer.current); if (why === "pinned") tag.current?.focus(); setWhy(null); };
  const hover = (e: React.PointerEvent) => {
    if (e.pointerType !== "mouse") return;
    clearTimeout(timer.current);
    const enters = e.type === "pointerenter";
    if (enters && why) return; // open already
    timer.current = setTimeout(() => setWhy((now) => (enters ? now ?? "hover" : now === "hover" ? null : now)), HOVER_MS[enters ? "pointerenter" : "pointerleave"]);
  };
  useEffect(() => () => clearTimeout(timer.current), []);
  useEffect(() => { // the mouse leaves focus where it was, so Escape is heard on the whole page
    if (why !== "hover") return;
    const escape = (e: KeyboardEvent) => { if (e.key !== "Escape") return; clearTimeout(timer.current); setWhy(null); };
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [why]);
  const canOpen = onReviewer && r.source === "google" && !!r.author?.id && /^\d{10,32}$/.test(r.author.id);
  return (
    <li className="rev" onKeyDown={(e) => { if (why && e.key === "Escape") { e.stopPropagation(); close(); } }}>
      <div className="meta">
        <div><Stars n={r.stars} /></div>
        <div className="d sm"><b>{day(r.date) || "No date"}</b><br /><span className="muted">{r.link ? <a href={r.link} target="_blank" rel="noreferrer" className="!text-inherit">{SOURCE_SHORT[r.source]}</a> : SOURCE_SHORT[r.source]}</span></div>
      </div>
      <div className="tx">
        {r.title && <p className="title">{r.title}</p>}
        <p className="whitespace-pre-line">{text ? (cut ? `${text.slice(0, LONG).trimEnd()}… ` : text) : <span className="muted">Stars only, no text</span>}{cut && <button type="button" className="linkish" onClick={() => setWhole(true)}>Read it all</button>}</p>
        {!!photos.length && <div className="th">{photos.map((p, i) => <PhotoThumb key={p.photo_id} id={p.photo_id} alt={`Photo by ${name}`} onOpen={() => setPhoto(i)} />)}</div>}
        {r.owner_reply?.text && <details className="reply"><summary>Reply from the business{day(r.owner_reply.date) && `, ${day(r.owner_reply.date)}`}</summary><p className="mt-2 whitespace-pre-line">{r.owner_reply.text}</p></details>}
      </div>
      <div className="jd">
        <button type="button" className="tag" ref={tag} aria-expanded={!!why} aria-controls={why ? whyId : undefined} onPointerEnter={hover} onPointerLeave={hover} onClick={() => { clearTimeout(timer.current); if (why === "pinned") close(); else setWhy("pinned"); }}>{REVIEW_LABELS[r.verdict]}<Info size={16} aria-hidden /></button>
        <div className="mt-1.5">
          {canOpen ? <button type="button" className="who" onClick={() => onReviewer(r.author!.id!, name)}>{name}</button> : <span className={cn("who")}>{name}</span>}{" "}
          {r.author?.reviews != null && <span className="sm muted">{count(r.author.reviews, "review")}</span>}
        </div>
      </div>
      {why && <Why review={r} id={whyId} pinned={why === "pinned"} onClose={close} onHover={hover} />}
      <Lightbox photos={photos} at={photo} onMove={setPhoto} onClose={() => setPhoto(null)} job={job} />
    </li>
  );
}
