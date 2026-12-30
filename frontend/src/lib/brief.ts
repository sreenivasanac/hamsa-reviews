/** What the brief and its evidence have in common: which claim stands on which reviews. */
import type { Brief, Problem, Review } from "./api";
import { MAX_IDS, SOURCE_SHORT } from "./constants";
import { count, day } from "./format";
import { citationSearch } from "./urlState";

export interface Claim { id: string; text: string; ids: string[] }

export function claimsOf(brief: Brief): Claim[] {
  const all = (kind: string, items: { text: string; ids: string[] }[]) => items.map((x, i) => ({ id: `${kind}-${i}`, ...x }));
  return [
    ...all("problem", brief.problems_to_watch.map((x) => ({ text: x.problem, ids: x.supporting_review_ids }))),
    ...all("question", brief.questions_to_ask.map((x) => ({ text: x.question, ids: x.supporting_review_ids }))),
    ...all("caveat", brief.hidden_caveats_in_positive_reviews.map((x) => ({ text: x.caveat, ids: x.supporting_review_ids }))),
    ...all("strength", brief.strengths.map((x) => ({ text: x.strength, ids: x.supporting_review_ids }))),
  ];
}

/** The claim an address with `ids` came from, so a reloaded or shared link still names it. */
export const claimFor = (brief: Brief, ids: string): Claim | undefined => claimsOf(brief).find((c) => new URLSearchParams(citationSearch(c.ids, null)).get("ids") === ids);

export const PERIODS: { id: Problem["recency"]; label: string; old: boolean }[] = [
  { id: "last_6_months", label: "Last 6 months", old: false }, { id: "6_12_months", label: "6 to 12 months ago", old: false },
  { id: "older", label: "Older than a year", old: true }, { id: "community_only", label: "Only on Reddit", old: true },
];

/** The reviews the brief itself quotes or shows photos from: one request for all of them. */
export function quotedIds(brief: Brief): string[] {
  const ids = [...brief.hidden_caveats_in_positive_reviews.map((c) => c.supporting_review_ids[0]), ...brief.genuine_photo_strip.map((p) => p.review_id)];
  return [...new Set(ids.filter((x): x is string => !!x))].slice(0, MAX_IDS);
}

export const reviewLine = (r: Review) => [day(r.date), SOURCE_SHORT[r.source], count(r.stars, "star")].filter(Boolean).join(", ");
