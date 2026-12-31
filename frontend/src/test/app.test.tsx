import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "@/App";
import { brief, job, result, review, serve } from "./world";

const Address = () => { const { pathname, search } = useLocation(); return <output data-testid="address">{pathname + search}</output>; };
const open = (address: string) => render(<MemoryRouter initialEntries={[address]}><App /><Address /></MemoryRouter>);
const address = () => screen.getByTestId("address").textContent;
const streams: string[] = [];

beforeEach(() => {
  streams.length = 0;
  vi.stubGlobal("EventSource", class { constructor(url: string) { streams.push(url); } addEventListener() {} close() {} });
  Element.prototype.scrollIntoView = vi.fn<() => void>();
  window.scrollTo = vi.fn<() => void>() as typeof window.scrollTo;
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const page = (...ids: string[]) => ({ results: ids.map(review), total: ids.length, page: 1, page_size: 20 });

it("sends links of the first version to the brief", async () => {
  serve({ "/api/result/ChIJcafe": result() });
  open("/?place=ChIJcafe");
  await screen.findByRole("heading", { level: 1, name: "Proceed with precautions" });
  expect(address()).toBe("/brief/ChIJcafe");
});

it("offers to look a business up when it has no brief", async () => {
  serve({});
  open("/brief/ChIJnobody");
  expect(await screen.findByRole("button", { name: "Analyze this business" })).toBeTruthy();
});

it("opens a claim's own reviews without the default filter, names the claim and leads back to it", async () => {
  const calls = serve({ "/api/result/ChIJcafe": result(), "/api/result/ChIJcafe/reviews": page("google:a", "google:b") });
  open("/brief/ChIJcafe");
  await userEvent.click(await screen.findByRole("link", { name: "Read 2 reviews" }));
  expect(await screen.findByText(/behind “Cold soup”/)).toBeTruthy();
  const asked = calls.filter((c) => c.path.endsWith("/reviews")).at(-1)!.query;
  expect([asked.get("ids"), asked.has("verdict"), asked.has("job")]).toEqual(["google:a,google:b", false, false]);
  await userEvent.click(screen.getByRole("link", { name: "Back to brief" }));
  expect(document.activeElement?.id).toBe("problem-0");
});

it("keeps a private run's id on every link and request of its report", async () => {
  const calls = serve({
    "/api/job/run1": job({ stage: "done", focused_report: result(), focused_brief: brief({ is_public_brief: false, visit_purpose: "A birthday" }) }),
    "/api/result/ChIJcafe/reviews": page("google:a"),
  });
  open("/brief/ChIJcafe?job=run1");
  expect(await screen.findByText(/Written for “A birthday”/)).toBeTruthy();
  for (const name of ["Evidence", "Read 2 reviews", "Read 1 review"]) expect(screen.getByRole("link", { name }).getAttribute("href")).toContain("job=run1");
  await userEvent.click(screen.getByRole("link", { name: "Evidence" }));
  await screen.findByText("Text of google:a");
  const reviews = calls.filter((c) => c.path.endsWith("/reviews"));
  expect(reviews.length).toBeGreaterThan(0);
  expect(reviews.every((c) => c.query.get("job") === "run1")).toBe(true);
});

it("says why an incomplete brief was not published, and who can open it", async () => {
  serve({ "/api/job/run1": job({ stage: "done", warnings: ["Grok gave 2 questions."], focused_report: result(), focused_brief: brief({ is_public_brief: false }) }), "/api/result/ChIJcafe/reviews": page() });
  open("/brief/ChIJcafe?job=run1");
  expect(await screen.findByText("This brief is incomplete, so it was not published.")).toBeTruthy();
  expect(screen.getByText(/Grok gave 2 questions/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /Share/ })).toBeNull();
});

it("says so when the reviews cannot be loaded, and loads them on a second try", async () => {
  let broken = true;
  serve({ "/api/result/ChIJcafe": result(), "/api/result/ChIJcafe/reviews": () => { if (broken) throw new TypeError("offline"); return page("google:a"); } });
  open("/brief/ChIJcafe?tab=evidence");
  await screen.findByRole("heading", { name: "The reviews did not load" });
  broken = false;
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Text of google:a")).toBeTruthy();
});

it("sends the keys in the one request that starts the run and keeps them nowhere else", async () => {
  const stored = vi.spyOn(Storage.prototype, "setItem");
  const estimate = { providers: [{ provider: "jev", model: "jev-1.16.0", for: "judging", usd: 0.06 }, { provider: "grok", model: "grok-4.7", for: "writing the brief", usd: 0.16 }], total_usd: 0.22, max_total_usd: 0.49, reviews: 90, seconds: 60, warnings: ["Reads 90 of 90."] };
  const calls = serve({ "/api/job/run1": job(), "/api/estimate": estimate, "/api/analyze": job({ stage: "working", label: "Reading reviews" }) });
  open("/run/run1");
  const run = await screen.findByRole("button", { name: "Run this brief" });
  expect(await screen.findByText(/About \$0\.22/)).toBeTruthy();
  expect(run).toHaveProperty("disabled", true);
  await userEvent.type(screen.getByLabelText("Jev API key"), "SECRET-jev");
  await userEvent.type(screen.getByLabelText("Grok API key"), "SECRET-grok");
  await waitFor(() => expect(run).toHaveProperty("disabled", false));
  await userEvent.click(run);
  await waitFor(() => expect(calls.some((c) => c.path === "/api/analyze")).toBe(true));
  const carrying = calls.filter((c) => (c.body + c.query + c.path).includes("SECRET"));
  expect(carrying.map((c) => c.path)).toEqual(["/api/analyze"]);
  expect(JSON.parse(carrying[0]!.body).keys).toEqual({ jev: "SECRET-jev", grok: "SECRET-grok" });
  expect(stored).not.toHaveBeenCalled();
  expect(document.cookie + address() + streams.join()).not.toContain("SECRET");
  expect(document.body.innerHTML).not.toContain("SECRET");
});
