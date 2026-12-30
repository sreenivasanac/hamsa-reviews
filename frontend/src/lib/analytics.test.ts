import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import { routeOf } from "./analytics";

describe("analytics sees the kind of page and nothing a visitor typed or owns", () => {
  it.each([
    ["/", "/"],
    ["/run/1cwguvsSLnmbI4HVQO6eKw", "/run"],
    ["/brief/ChIJhotelValencia01", "/brief/ChIJhotelValencia01"],
    ["/brief/a/b", "/other"],
    ["/anything", "/other"],
  ])("%s is counted as %s", (path, wanted) => expect(routeOf(path)).toBe(wanted));

  it("never lets a run id through", () => {
    fc.assert(fc.property(fc.stringMatching(/^[A-Za-z0-9_-]{22}$/), (id) => { expect(routeOf(`/run/${id}`)).toBe("/run"); }));
  });
});
