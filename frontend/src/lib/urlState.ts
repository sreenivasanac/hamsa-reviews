/** The part of a view that lives in the address bar, so a reload, Back or a shared link shows the same thing. */
import type { PlaceBody } from "./api";
import { MAX_IDS, MAX_IDS_CHARS } from "./constants";

type Field = { choices?: readonly string[]; fallback: string };
type Spec = Record<string, Field>;
export type StateOf<S extends Spec> = { [K in Exclude<keyof S, "page">]: string } & { page: number };

const text: Field = { fallback: "" };
const one = (...choices: string[]): Field => ({ choices, fallback: choices[0]! });

export const DIRECTORY = {
  q: text, city: text, category: text, verdict: one("", "recommended", "proceed_with_precautions", "high_risk", "not_enough_evidence"),
  gap: one("", "0.5", "1"), sort: one("recent", "gap", "rating", "name"), page: { fallback: "1" },
} satisfies Spec;

export const EVIDENCE = {
  ids: text, q: text, has_photos: one("", "true"),
  verdict: one("genuine", "filtered", "all", "judged", "genuine_detailed", "genuine_brief", "staff_solicited", "ai_generated", "generic", "empty", "suspicious", "unscored"),
  source: one("", "google", "yelp", "tripadvisor", "trustpilot"), stars: one("", "5", "4", "3", "2", "1"), fetch_bucket: one("", "low_star", "recent"),
  sort: one("newest", "oldest", "stars_low", "stars_high", "problem", "weight"), page: { fallback: "1" },
} satisfies Spec;

/** A Yelp business id, as the server recognises it. */
export const YELP_ID = /^(?=.*[A-Z0-9_])[\w-]{22}$/;
const PAGE = /^[1-9]\d{0,3}$|^10000$/;

export function readState<S extends Spec>(spec: S, params: URLSearchParams): StateOf<S> {
  const read = Object.entries(spec).map(([name, field]) => {
    const value = params.get(name) ?? field.fallback;
    if (name === "page") return [name, PAGE.test(value) ? Number(value) : 1];
    return [name, field.choices && !field.choices.includes(value) ? field.fallback : value];
  });
  return Object.fromEntries(read) as StateOf<S>;
}

/** The address with some fields changed. Parameters of other parts of the page stay; a changed filter goes back to page 1. */
export function writeState<S extends Spec>(spec: S, params: URLSearchParams, change: Partial<StateOf<S>>): URLSearchParams {
  const next = new URLSearchParams(params);
  for (const [name, value] of Object.entries({ page: 1, ...change })) {
    if (String(value) === spec[name]!.fallback) next.delete(name);
    else next.set(name, String(value));
  }
  return next;
}

/** The Evidence tab showing only the reviews behind one claim. A private run names itself, or its evidence would not be found. */
export function citationSearch(ids: string[], job: string | null): string {
  const kept: string[] = [];
  for (const id of ids.slice(0, MAX_IDS)) if ([...kept, id].join().length <= MAX_IDS_CHARS) kept.push(id);
  return `?${new URLSearchParams({ tab: "evidence", ids: kept.join(), ...(job ? { job } : {}) })}`;
}

/** What to look up for a brief's address when there is no brief yet; null when the address does not say enough. */
export function placeRequestFor(key: string): PlaceBody | null {
  if (key.startsWith("ChIJ")) return { pick: { id: key } };
  if (/^0x[0-9a-f]+_0x[0-9a-f]+$/.test(key)) return { pick: { id: key.replace("_", ":") } };
  if (key.startsWith("yelp_")) {
    const id = key.slice(5);
    return { q: YELP_ID.test(id) ? id : `https://www.yelp.com/biz/${id}` };
  }
  return null;
}
