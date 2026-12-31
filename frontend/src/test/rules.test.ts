import { expect, it } from "vitest";
import { noReviewsTitle } from "@/components/EvidenceView";
import { factsAbout } from "@/components/ReviewCard";
import { chosenListings } from "@/components/RunSetupPanel";
import { claimFor } from "@/lib/brief";
import { applyEvent } from "@/lib/useJob";
import { brief, job, listing, review } from "./world";

const listings = [listing("google", "g1"), listing("google", "g2", { selected: true }), listing("yelp", "y1", { selected: true }), listing("tripadvisor", "t1")];
it.each([
  ["the sure matches", {}, ["g2", "y1"]], ["the visitor's own pick", { google: "g1" }, ["g1", "y1"]], ["a site left out", { yelp: null }, ["g2"]], ["a site the search was unsure of", { tripadvisor: "t1" }, ["g2", "y1", "t1"]],
])("reads %s", (_, picked, ids) => expect(chosenListings(listings, picked).map((x) => x.id)).toEqual(ids));

it("follows a run through its stream", () => {
  const start = applyEvent(null, { name: "snapshot", data: job({ stage: "working" }) });
  const reading = applyEvent(start, { name: "progress", data: { label: "Reading reviews", done: 5, total: 90 } });
  const judging = applyEvent(reading, { name: "progress", data: { label: "Judging each review", done: 0, total: 0 } });
  const warned = applyEvent(applyEvent(judging, { name: "warning", data: { message: "Yelp stopped." } }), { name: "warning", data: { message: "Yelp stopped." } });
  expect(warned).toMatchObject({ job: { label: "Judging each review", warnings: ["Yelp stopped."], place: { name: "Cafe" } }, steps: { "Reading reviews": 90 } });
  expect(applyEvent(warned, { name: "error", data: job({ stage: "error", error: "Bad key" }) })).toMatchObject({ job: { stage: "error", error: "Bad key" }, steps: { "Reading reviews": 90 } });
  expect(applyEvent(null, { name: "progress", data: { label: "x" } })).toBeNull();
});

it("names the claim behind an address", () => {
  expect(claimFor(brief(), "google:a,google:b")).toMatchObject({ id: "problem-0", text: "Cold soup" });
  expect(claimFor(brief(), "google:zzz")).toBeUndefined();
});

it.each([
  [{ verdict: "genuine", stars: "2", source: "yelp", q: "loaner" }, "No genuine 2 star Yelp reviews mention “loaner”"],
  [{ verdict: "all", stars: "", source: "", q: "" }, "No reviews match these filters"], [{ verdict: "suspicious", stars: "", source: "", q: "" }, "No “Suspicious” reviews match these filters"],
])("says what was not found: %o", (view, title) => expect(noReviewsTitle(view)).toBe(title));

it("states only the facts that are there", () => {
  expect(factsAbout(review("google:a"))).toEqual([]);
  expect(factsAbout({ ...review("google:a"), forensics: { week_review_count: 1, typical_week_count: 2, reviews_within_10min: 0 } })).toEqual([]);
  const busy = { ...review("google:a"), author: { name: "A", id: null, url: null, reviews: 1 }, forensics: { week_review_count: 14, typical_week_count: 2, reviews_within_10min: 1 }, pangram: { fraction_ai: 0.98, short_text_caveat: "Short text." } };
  expect(factsAbout(busy)).toEqual(["Only review on this account", "14 reviews arrived that week; 2 is usual", "1 other review came within 10 minutes", "Pangram reads 98% of the text as AI-written", "Short text."]);
});
