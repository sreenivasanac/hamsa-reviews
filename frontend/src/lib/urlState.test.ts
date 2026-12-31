import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import { DIRECTORY, EVIDENCE, citationSearch, placeRequestFor, readState, writeState, type StateOf } from "./urlState";

const text = fc.string({ unit: "grapheme", minLength: 1, maxLength: 30 }).map((s) => s.trim()).filter(Boolean);
const orEmpty = fc.oneof(fc.constant(""), text);
const page = fc.integer({ min: 1, max: 10_000 });

describe("the address bar holds the view", () => {
  it("reads back every directory view it writes", () => {
    const view: fc.Arbitrary<StateOf<typeof DIRECTORY>> = fc.record({
      q: orEmpty, city: orEmpty, category: orEmpty, page,
      verdict: fc.constantFrom(...DIRECTORY.verdict.choices!), gap: fc.constantFrom(...DIRECTORY.gap.choices!), sort: fc.constantFrom(...DIRECTORY.sort.choices!),
    });
    fc.assert(fc.property(view, (v) => { expect(readState(DIRECTORY, writeState(DIRECTORY, new URLSearchParams(), v))).toEqual(v); }));
  });

  it("reads back every evidence view it writes, and keeps the tab and the private run", () => {
    const view: fc.Arbitrary<StateOf<typeof EVIDENCE>> = fc.record({
      ids: orEmpty, q: orEmpty, page, has_photos: fc.constantFrom("", "true"),
      verdict: fc.constantFrom(...EVIDENCE.verdict.choices!), source: fc.constantFrom(...EVIDENCE.source.choices!), stars: fc.constantFrom(...EVIDENCE.stars.choices!),
      fetch_bucket: fc.constantFrom(...EVIDENCE.fetch_bucket.choices!), sort: fc.constantFrom(...EVIDENCE.sort.choices!),
    });
    fc.assert(fc.property(view, (v) => {
      const written = writeState(EVIDENCE, new URLSearchParams("tab=evidence&job=abc"), v);
      expect(readState(EVIDENCE, written)).toEqual(v);
      expect([written.get("tab"), written.get("job")]).toEqual(["evidence", "abc"]);
    }));
  });

  it("falls back to the default for anything it does not know", () => {
    const bad = new URLSearchParams("verdict=nice&sort=DROP&page=-3&stars=9&source=foursquare");
    expect(readState(EVIDENCE, bad)).toMatchObject({ verdict: "genuine", sort: "newest", page: 1, stars: "", source: "" });
    for (const page of ["0", "1.5", "abc", "1e9", ""]) expect(readState(DIRECTORY, new URLSearchParams({ page })).page).toBe(1);
  });

  it("leaves defaults out of the address, and a changed filter starts at page 1", () => {
    expect(writeState(DIRECTORY, new URLSearchParams("page=4&city=Gilroy"), { city: "" }).toString()).toBe("");
    expect(writeState(DIRECTORY, new URLSearchParams("page=4&city=Gilroy"), { sort: "gap" }).toString()).toBe("city=Gilroy&sort=gap");
    expect(writeState(DIRECTORY, new URLSearchParams("city=Gilroy"), { page: 2 }).toString()).toBe("city=Gilroy&page=2");
  });
});

describe("a citation opens exactly the reviews behind it", () => {
  it("names the reviews, and the private run only when there is one", () => {
    expect(new URLSearchParams(citationSearch(["google:1", "yelp:2"], null)).get("ids")).toBe("google:1,yelp:2");
    expect(citationSearch(["google:1"], null)).not.toContain("job");
    const priv = new URLSearchParams(citationSearch(["google:1"], "run_9"));
    expect([priv.get("tab"), priv.get("job")]).toEqual(["evidence", "run_9"]);
  });

  it("never asks for more reviews than the server accepts", () => {
    const ids = Array.from({ length: 80 }, (_, i) => `google:${i}`);
    expect(new URLSearchParams(citationSearch(ids, null)).get("ids")!.split(",")).toHaveLength(50);
    const long = Array.from({ length: 50 }, (_, i) => `google:${"x".repeat(100)}${i}`);
    expect(new URLSearchParams(citationSearch(long, null)).get("ids")!.length).toBeLessThanOrEqual(2000);
  });
});

describe("a brief that is missing can be made from its address", () => {
  it.each([
    ["ChIJhotelValencia01", { pick: { id: "ChIJhotelValencia01" } }],
    ["0x8091e3270d81b339_0x9fde261ccb5c799e", { pick: { id: "0x8091e3270d81b339:0x9fde261ccb5c799e" } }],
    ["yelp_Bi3op1vpUZy5rgqMDyqEFA", { q: "Bi3op1vpUZy5rgqMDyqEFA" }],
    ["yelp_hotel-valencia-san-jose", { q: "https://www.yelp.com/biz/hotel-valencia-san-jose" }],
    ["trustpilot_example_com", null],
    ["tripadvisor_225", null],
    ["anything", null],
  ])("%s", (key, wanted) => expect(placeRequestFor(key)).toEqual(wanted));
});
