import { Check, Copy, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import type { Brief, Problem, RedditPost, Review } from "@/lib/api";
import { PERIODS } from "@/lib/brief";
import { copyText } from "@/lib/copy";
import { count, day } from "@/lib/format";
import { Cite } from "./Cite";
import { PhotoStrip } from "./PhotoStrip";
import { ReviewCard } from "./ReviewCard";
import { ReviewerDrawer } from "./ReviewerDrawer";
import { Button } from "./ui/button";

function Flag({ problem: p, id, job }: { problem: Problem; id: string; job: string | null }) {
  return (
    <li className="flag" id={id} tabIndex={-1}>
      {p.severity === "high" && <span className="serious"><TriangleAlert size={16} aria-hidden />Serious</span>}
      <h4>{p.problem}</h4>
      <p>{p.detail}</p>
      <div className="facts">
        {p.how_often && <span>{p.how_often.replace(/^./, (x) => x.toUpperCase())}</span>}
        {p.latest_date && <span>Latest {day(p.latest_date)}</span>}
        <Cite ids={p.supporting_review_ids} job={job} />
        {p.reddit_urls.map((url, i) => <a key={url} className="cite" href={url} target="_blank" rel="noreferrer">Reddit thread{p.reddit_urls.length > 1 && ` ${i + 1}`}</a>)}
      </div>
    </li>
  );
}

/** Which questions were asked already. The report keeps them, so that reading a review does not lose them. */
export interface Ticks { has: (question: string) => boolean; set: (question: string, on: boolean) => void }

function Questions({ brief, job, ticks }: { brief: Brief; job: string | null; ticks: Ticks }) {
  const copy = async () => {
    const text = brief.questions_to_ask.map((q) => `- ${q.question}`).join("\n");
    if (await copyText(text)) toast.success("Questions copied");
    else toast.error("The questions could not be copied. Select them on the page instead.");
  };
  return (
    <section className="sheet">
      <h2>Questions to ask before you commit</h2>
      {brief.questions_to_ask.length ? (
        <>
          <ul className="qs">
            {brief.questions_to_ask.map((q, i) => (
              <li className="q" key={i} id={`question-${i}`} tabIndex={-1}>
                <div className="relative">
                  <input type="checkbox" id={`asked-${i}`} checked={ticks.has(q.question)} onChange={(e) => ticks.set(q.question, e.target.checked)} />
                  <span className="box"><i><Check size={16} strokeWidth={3} aria-hidden /></i></span>
                </div>
                <div><label htmlFor={`asked-${i}`}>{q.question}</label><p>{q.why}</p><Cite ids={q.supporting_review_ids} job={job} /></div>
              </li>
            ))}
          </ul>
          <Button variant="main" className="mt-3.5 w-full" onClick={copy}><Copy size={20} aria-hidden />Copy questions</Button>
        </>
      ) : <p className="mt-3">The genuine reviews did not back up any question worth asking.</p>}
    </section>
  );
}

const SHORT_LIST = 5;

/** The report itself. `quoted` holds the reviews it quotes, once they have arrived. */
export function BriefView({ brief, reddit, quoted, genuine, job, ticks, side }: {
  brief: Brief; reddit: RedditPost[] | null; quoted: Map<string, Review>; genuine: Review[] | null; job: string | null; ticks: Ticks; side: React.ReactNode;
}) {
  const [who, setWho] = useState<{ id: string; name: string } | null>(null);
  const problems = brief.problems_to_watch.map((problem, i) => ({ problem, id: `problem-${i}` }));
  const caveats = brief.hidden_caveats_in_positive_reviews;
  const thin = brief.verdict_tier === "not_enough_evidence" && !!genuine?.length && !problems.length;
  return (
    <div className="wrap">
      <div className={thin && !brief.questions_to_ask.length ? undefined : "two"}>
        {thin ? (
          <section className="sheet">
            <h2>{genuine.length === 1 ? "The one genuine review" : `The ${genuine.length} genuine reviews`}</h2>
            <ul>{genuine.map((r) => <ReviewCard key={r.id} review={r} job={job} onReviewer={(id, name) => setWho({ id, name })} />)}</ul>
            <ReviewerDrawer who={who} onClose={() => setWho(null)} />
          </section>
        ) : (
          <section className="sheet">
            <h2>Watch out for</h2>
            {!problems.length && <p className="mt-3">{brief.verdict_tier === "not_enough_evidence" ? "Too few genuine reviews to say what to watch out for." : "Genuine reviews report no problem worth a warning."}</p>}
            {PERIODS.map(({ id, label, old }) => {
              const own = problems.filter((x) => x.problem.recency === id);
              return !!own.length && <section className={old ? "group old" : "group"} key={id}><h3><span className="when">{label}</span></h3><ul>{own.map((x) => <Flag key={x.id} {...x} job={job} />)}</ul></section>;
            })}
          </section>
        )}
        <div className="stack stick !gap-6">{(!thin || !!brief.questions_to_ask.length) && <Questions brief={brief} job={job} ticks={ticks} />}{side}</div>
      </div>
      <div className="stack mt-12 !gap-12">
        <PhotoStrip job={job} photos={brief.genuine_photo_strip.map((p) => ({ ...p, review: quoted.get(p.review_id) }))} />
        {(!thin || !!caveats.length || !!brief.strengths.length) && (
          <div className="halves">
            <section className="sheet">
              <h2>Catches inside 4 and 5 star reviews</h2>
              {caveats.length ? caveats.map((c, i) => {
                const review = quoted.get(c.supporting_review_ids[0] ?? "");
                return (
                  <div className="cav" key={i} id={`caveat-${i}`} tabIndex={-1}>
                    <p>{c.caveat}</p>
                    {review?.text && <blockquote>“{review.text.trim()}”</blockquote>}
                    <Cite ids={c.supporting_review_ids} job={job}>{c.supporting_review_ids.length === 1 && review ? `${count(review.stars, "star")}, ${day(review.date)}` : undefined}</Cite>
                  </div>
                );
              }) : <p className="mt-3">None found.</p>}
            </section>
            <section className="sheet">
              <h2>What people genuinely like</h2>
              {brief.strengths.length ? <ul className="str mt-2">{brief.strengths.map((s, i) => <li key={i} id={`strength-${i}`} tabIndex={-1}><span>{s.strength}</span><Cite ids={s.supporting_review_ids} job={job} /></li>)}</ul> : <p className="mt-3">None found.</p>}
            </section>
          </div>
        )}
        <section className="notes">
          {brief.who_it_suits && <div><h3>Who it suits</h3><p>{brief.who_it_suits}</p></div>}
          {brief.source_comparison && <div><h3>How the sites compare</h3><p>{brief.source_comparison}</p></div>}
          <div>
              <h3>Reddit</h3>
              <p>{brief.community_notes ?? (!reddit ? "Reddit could not be searched for this brief." : reddit.length ? "These threads name the business. The brief drew nothing from them." : "No threads about this business.")}</p>
              {!!reddit?.length && <ul className="mt-2">{reddit.slice(0, SHORT_LIST).map((post) => <li key={post.id}>{post.url ? <a className="cite" href={post.url} target="_blank" rel="noreferrer">{post.title}</a> : post.title}{post.content_state === "title_only" && <span className="sm muted"> Only its title could be read</span>}</li>)}</ul>}
          </div>
        </section>
      </div>
    </div>
  );
}
