/** Visitor flows where a slow answer, a second click or a change of tab used to show or buy the wrong thing. */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation, useNavigate } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "@/App";
import type { Estimate } from "@/lib/api";
import { openChecks } from "@/lib/receipts";
import { brief, job, listing, result, review, serve } from "./world";

const Address = () => { const { pathname, search } = useLocation(); return <output data-testid="address">{pathname + search}</output>; };
let go: ReturnType<typeof useNavigate>;
const Router = () => { go = useNavigate(); return null; };
const open = (address: string) => render(<MemoryRouter initialEntries={[address]}><App /><Address /><Router /></MemoryRouter>);
const address = () => screen.getByTestId("address").textContent!;
const later = <T,>() => { let give!: (value: T) => void; const answer = new Promise<T>((r) => { give = r; }); return { answer, give }; };
const page = (...ids: string[]) => ({ results: ids.map(review), total: ids.length, page: 1, page_size: 20 });
const card = { results: [], total: 0, page: 1, page_size: 10, facets: { cities: ["Gilroy"], categories: [] } };
const price = (reviews: number, more: Partial<Estimate> = {}): Estimate => ({
  providers: [{ provider: "jev", model: "jev-1.16.0", for: "judging each review", usd: 0.06 }, { provider: "grok", model: "grok-4.7", for: "writing the brief", usd: 0.16 },
    { provider: "pangram", model: "pangram-4.2", for: "checking long reviews for AI text", usd: 0.4, reviews: 9 }],
  total_usd: 0.22, max_total_usd: 0.49, reviews, seconds: 120, warnings: [], ...more,
});
const runButton = () => screen.findByRole("button", { name: "Run this brief" });

beforeEach(() => {
  vi.stubGlobal("EventSource", class { addEventListener() {} close() {} });
  Element.prototype.scrollIntoView = vi.fn<() => void>();
  window.scrollTo = vi.fn<() => void>() as typeof window.scrollTo;
});
afterEach(() => { cleanup(); openChecks.clear(); vi.unstubAllGlobals(); });

// --- home ---------------------------------------------------------------------
const home = { "/api/directory": card, "/api/recent": card, "/api/health": { treg_remaining: 5 } };
const cafe = { results: [listing("google", "ChIJcafe", { name: "Cafe" })] };
const name = () => screen.getByLabelText("Business name or link");

it.each(["{Enter}", "{ArrowDown}{Enter}"])("opens a suggestion from the keyboard with %s, once", async (keys) => {
  const calls = serve({ ...home, "/api/suggest": cafe, "/api/place": job() , "/api/job/run1": job(), "/api/estimate": price(90) });
  open("/");
  await userEvent.type(name(), "cafe");
  await screen.findByRole("option", { name: /Cafe/ });
  await userEvent.keyboard(keys);
  await waitFor(() => expect(address()).toBe("/run/run1"));
  expect(calls.filter((c) => c.path === "/api/place").map((c) => JSON.parse(c.body).pick.id)).toEqual(["ChIJcafe"]);
});

it("does not search again for the name it has just filled in", async () => {
  const calls = serve({ ...home, "/api/suggest": cafe, "/api/place": () => new Promise(() => {}) });
  open("/");
  await userEvent.type(name(), "caf");
  await userEvent.click(await screen.findByRole("option", { name: /Cafe/ }));
  await new Promise((r) => setTimeout(r, 400));
  expect(calls.filter((c) => c.path === "/api/suggest").map((c) => c.query.get("q"))).toEqual(["caf"]);
});

it("lets a pick that failed be searched and chosen again", async () => {
  const calls = serve({ ...home, "/api/suggest": cafe, "/api/place": () => new Response(JSON.stringify({ error: "The review site did not answer." }), { status: 502 }) });
  open("/");
  await userEvent.type(name(), "caf");
  await userEvent.click(await screen.findByRole("option", { name: /Cafe/ }));
  await screen.findByText("The review site did not answer.");
  await userEvent.type(screen.getByLabelText("Near"), "Gilroy");
  await userEvent.click(screen.getByRole("button", { name: "Look it up" }));
  await userEvent.click(await screen.findByRole("option", { name: /Cafe/ }));
  await waitFor(() => expect(calls.filter((c) => c.path === "/api/place")).toHaveLength(2));
  expect(calls.filter((c) => c.path === "/api/suggest").at(-1)!.query.get("near")).toBe("Gilroy");
});

it.each([["the name", () => userEvent.type(name(), " north{Enter}")], ["the place", async () => { await userEvent.type(screen.getByLabelText("Near"), "Gilroy"); await userEvent.type(name(), "{Enter}"); }]])(
  "never picks a match of the search before when %s has changed", async (_, change) => {
    const calls = serve({ ...home, "/api/suggest": (q: URLSearchParams) => (q.get("q") === "cafe" && !q.get("near") ? cafe : new Promise(() => {})), "/api/place": job() });
    open("/");
    await userEvent.type(name(), "cafe");
    await screen.findByRole("option", { name: /Cafe/ });
    await change();
    expect(screen.queryByRole("option")).toBeNull();
    expect(calls.some((c) => c.path === "/api/place")).toBe(false);
  });

it("looks up a pasted Yelp id", async () => {
  const calls = serve({ ...home, "/api/place": job(), "/api/job/run1": job(), "/api/estimate": price(90) });
  open("/");
  await userEvent.type(name(), "Bi3op1vpUZy5rgqMDyqEFA");
  await userEvent.click(screen.getByRole("button", { name: "Look it up" }));
  await waitFor(() => expect(calls.find((c) => c.path === "/api/place")?.body).toBe('{"q":"Bi3op1vpUZy5rgqMDyqEFA"}'));
  expect(calls.some((c) => c.path === "/api/suggest")).toBe(false);
});

it("suggests businesses for a name with a dot, and still reads it as a domain on Enter", async () => {
  const calls = serve({ ...home, "/api/suggest": cafe, "/api/place": job(), "/api/job/run1": job(), "/api/estimate": price(90) });
  open("/");
  await userEvent.type(name(), "J.Crew");
  await screen.findByRole("option", { name: /Cafe/ });
  await userEvent.keyboard("{Enter}");
  await waitFor(() => expect(calls.find((c) => c.path === "/api/place")?.body).toBe('{"q":"J.Crew"}'));
});

// --- filters --------------------------------------------------------------------
it("keeps a filter chosen while a search was still being typed", async () => {
  serve(home);
  open("/");
  await userEvent.type(screen.getByLabelText("Search briefs"), "cafe");
  await screen.findByRole("option", { name: "Gilroy" });
  await userEvent.selectOptions(screen.getByLabelText("City"), "Gilroy");
  await waitFor(() => expect(address()).toContain("q=cafe"));
  expect(address()).toContain("city=Gilroy");
});

it("drops half-typed text when the visitor goes back", async () => {
  serve(home);
  open("/");
  await userEvent.selectOptions(await screen.findByLabelText("Verdict"), "high_risk");
  await userEvent.type(screen.getByLabelText("Search briefs"), "cafe");
  act(() => { void go(-1); });
  await new Promise((r) => setTimeout(r, 400));
  expect(address()).toBe("/");
  expect(screen.getByLabelText<HTMLInputElement>("Search briefs").value).toBe("");
});

it("says nothing about a new filter until its answer is there", async () => {
  serve({ "/api/result/ChIJcafe": result(), "/api/result/ChIJcafe/reviews": (q: URLSearchParams) => (q.get("verdict") === "genuine" ? page() : new Promise(() => {})) });
  open("/brief/ChIJcafe?tab=evidence");
  await screen.findByRole("heading", { name: /No genuine reviews/ });
  await userEvent.selectOptions(screen.getByLabelText("Judged"), "filtered");
  expect(screen.queryByRole("heading", { name: /No .*reviews/ })).toBeNull();
});

it("shows every review after a claim's own, filtered ones too", async () => {
  const calls = serve({ "/api/result/ChIJcafe": result(), "/api/result/ChIJcafe/reviews": page("google:a") });
  open("/brief/ChIJcafe?tab=evidence&ids=google:a&stars=1&page=2");
  await userEvent.click(await screen.findByRole("button", { name: "Show all reviews" }));
  await waitFor(() => expect(address()).toContain("verdict=all"));
  const asked = calls.filter((c) => c.path.endsWith("/reviews")).at(-1)!.query;
  expect([...asked.keys()].toSorted()).toEqual(["page", "page_size", "sort"]);
  expect(asked.get("page")).toBe("1");
});

// --- buying a run -----------------------------------------------------------------
const setup = (more: Record<string, unknown> = {}, about = job({ sources: [listing("google", "ChIJcafe", { selected: true, reviews: 2000 })] })) =>
  serve({ "/api/job/run1": about, "/api/estimate": price(500), "/api/analyze": job({ stage: "working" }), ...more });
const fillKeys = async (...names: string[]) => { for (const n of names) await userEvent.type(await screen.findByLabelText(`${n} API key`), `key-${n}`); };

it("leaves a site out and takes it back from anywhere on its box or its name", async () => {
  serve({ "/api/job/run1": job(), "/api/estimate": price(90) });
  open("/run/run1");
  const box = await screen.findByRole<HTMLInputElement>("checkbox", { name: "Read Google Maps" });
  expect(box.checked).toBe(true);
  await userEvent.click(box.closest(".ck")!); // the 44px square a finger gets, not the 22px box in it
  expect(box.checked).toBe(false);
  await userEvent.click(screen.getByText("Google Maps"));
  expect(box.checked).toBe(true);
});

it("cannot be started at the price of an earlier choice", async () => {
  const slow = later<Estimate>();
  const calls = setup({ "/api/estimate": (_: URLSearchParams, init: RequestInit) => (JSON.parse(String(init.body)).per_site === 1500 ? slow.answer : price(500)) });
  open("/run/run1");
  await fillKeys("Jev", "Grok");
  await waitFor(async () => expect(await runButton()).toHaveProperty("disabled", false));
  await userEvent.click(screen.getByLabelText("1,500"));
  expect(await runButton()).toHaveProperty("disabled", true);
  fireEvent.submit((await runButton()).closest("form")!);
  expect(calls.some((c) => c.path === "/api/analyze")).toBe(false);
  slow.give(price(1500));
  await screen.findByText(/judging 1,500 reviews/);
  await userEvent.click(await runButton());
  await waitFor(() => expect(calls.some((c) => c.path === "/api/analyze")).toBe(true));
});

it("waits for the Pangram credit before a new paid check, and lets it be asked again", async () => {
  const slow = later<unknown>();
  let answer: () => unknown = () => slow.answer;
  const calls = setup({ "/api/pangram/balance": () => answer() });
  open("/run/run1");
  await userEvent.click(await screen.findByLabelText(/Check long reviews/));
  await fillKeys("Jev", "Grok", "Pangram");
  await waitFor(() => expect(calls.some((c) => c.path === "/api/pangram/balance")).toBe(true)); // without leaving the field
  expect(await runButton()).toHaveProperty("disabled", true);
  expect(screen.getByText("Checking your Pangram credit.")).toBeTruthy();
  fireEvent.submit((await runButton()).closest("form")!);
  expect(calls.some((c) => c.path === "/api/analyze")).toBe(false);
  slow.give(new Response(JSON.stringify({ error: "Pangram did not answer." }), { status: 502 }));
  await screen.findByText("Pangram did not answer.");
  expect(await runButton()).toHaveProperty("disabled", true);
  answer = () => ({ available_balance_usd: 5, sufficient_for_estimate: true });
  await userEvent.click(screen.getByRole("button", { name: "Check the credit again" }));
  await waitFor(async () => expect(await runButton()).toHaveProperty("disabled", false));
});

it("carries an open Pangram check into the next run, in memory only", async () => {
  const stored = vi.spyOn(Storage.prototype, "setItem");
  const done = job({ stage: "done", result: result(), warnings: ["Pangram has not finished yet."], pangram_resume_token: "RECEIPT", pangram_check: { status: "submitted", usd: 0.4 } });
  const calls = setup({
    "/api/job/run1": done, "/api/result/ChIJcafe": result(), "/api/place": job({ job_id: "run2" }), "/api/job/run2": job({ job_id: "run2" }),
    "/api/pangram/balance": { available_balance_usd: 0, sufficient_for_estimate: false },
  });
  open("/run/run1");
  await userEvent.click(await screen.findByRole("button", { name: "Run again" }));
  expect(await screen.findByLabelText(/Check long reviews/)).toHaveProperty("checked", true);
  expect(await screen.findByText("Estimated maximum $0.49")).toBeTruthy();
  await fillKeys("Jev", "Grok", "Pangram");
  await waitFor(async () => expect(await runButton()).toHaveProperty("disabled", false)); // paid already, so the empty account does not matter
  await userEvent.click(await runButton());
  await waitFor(() => expect(calls.some((c) => c.path === "/api/analyze")).toBe(true));
  expect(JSON.parse(calls.find((c) => c.path === "/api/analyze")!.body)).toMatchObject({ use_pangram: true, pangram_resume_token: "RECEIPT" });
  expect(calls.filter((c) => (c.path + c.query + c.body).includes("RECEIPT")).map((c) => c.path)).toEqual(["/api/analyze"]);
  expect(stored).not.toHaveBeenCalled();
  expect(address() + document.body.innerHTML).not.toContain("RECEIPT");
});

it("carries an open Pangram check from a private brief opened by its link", async () => {
  openChecks.clear(); // a new tab
  const done = job({ stage: "done", focused_report: result(), focused_brief: brief({ is_public_brief: false, visit_purpose: "A birthday" }), pangram_resume_token: "RECEIPT", pangram_check: { status: "submitted", usd: 0.4 } });
  const calls = setup({ "/api/job/run1": done, "/api/result/ChIJcafe": result(), "/api/result/ChIJcafe/reviews": page(), "/api/place": job({ job_id: "run2" }), "/api/job/run2": job({ job_id: "run2" }) });
  open("/brief/ChIJcafe?job=run1");
  await screen.findByText("Your Pangram check is still open.");
  await userEvent.click(screen.getByRole("button", { name: "Run again" }));
  expect(await screen.findByLabelText(/Check long reviews/)).toHaveProperty("checked", true);
  await fillKeys("Jev", "Grok", "Pangram");
  await waitFor(async () => expect(await runButton()).toHaveProperty("disabled", false));
  await userEvent.click(await runButton());
  await waitFor(() => expect(calls.some((c) => c.path === "/api/analyze")).toBe(true));
  expect(JSON.parse(calls.find((c) => c.path === "/api/analyze")!.body)).toMatchObject({ use_pangram: true, pangram_resume_token: "RECEIPT" });
});

it("asks for the credit again when the Pangram check is switched off and on", async () => {
  let answer: () => unknown = () => ({ available_balance_usd: 5, sufficient_for_estimate: true });
  const calls = setup({ "/api/pangram/balance": () => answer() });
  open("/run/run1");
  const check = await screen.findByLabelText(/Check long reviews/);
  await userEvent.click(check);
  await fillKeys("Jev", "Grok", "Pangram");
  await waitFor(async () => expect(await runButton()).toHaveProperty("disabled", false));
  await userEvent.click(check);
  await waitFor(async () => expect(await runButton()).toHaveProperty("disabled", false)); // priced without it
  answer = () => new Promise(() => {});
  await userEvent.click(check);
  await waitFor(() => expect(calls.filter((c) => c.path === "/api/pangram/balance")).toHaveLength(2));
  expect(await runButton()).toHaveProperty("disabled", true);
});

it("collects an unanswered Pangram check by default, and buys a new one only when asked and with enough credit", async () => {
  const stopped = job({ stage: "error", error: "Pangram did not answer.", pangram_resume_token: "RECEIPT", pangram_check: { status: "pending", usd: 1.2 }, sources: [listing("google", "ChIJcafe", { selected: true, reviews: 2000 })] });
  let credit = false;
  const calls = setup({ "/api/pangram/balance": () => ({ available_balance_usd: 0, sufficient_for_estimate: credit }) }, stopped);
  open("/run/run1");
  await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
  await fillKeys("Jev", "Grok", "Pangram");
  expect(await screen.findByText(/sends that same one again/)).toBeTruthy();
  expect(screen.getByText("Pangram, earlier check, only if it never arrived").parentElement!.textContent).toContain("$1.20");
  expect(screen.getByText("Estimated maximum $1.69")).toBeTruthy(); // 0.49 and the check that may still be billed
  await waitFor(async () => expect(await runButton()).toHaveProperty("disabled", false));
  expect(calls.filter((c) => c.path === "/api/estimate").some((c) => JSON.parse(c.body).verdict_provider === "grok" && JSON.parse(c.body).use_pangram)).toBe(false);
  await userEvent.click(screen.getByLabelText(/Buy a new check/));
  await screen.findByText(/Website credits do not count/);
  expect(await runButton()).toHaveProperty("disabled", true);
  credit = true;
  await userEvent.click(screen.getByLabelText(/Collect the earlier check/));
  await userEvent.click(screen.getByLabelText(/Buy a new check/));
  await waitFor(async () => expect(await runButton()).toHaveProperty("disabled", false));
  await userEvent.click(await runButton());
  await waitFor(() => expect(calls.some((c) => c.path === "/api/analyze")).toBe(true));
  const sent = JSON.parse(calls.find((c) => c.path === "/api/analyze")!.body);
  expect(sent.use_pangram).toBe(true);
  expect(sent).not.toHaveProperty("pangram_resume_token");
});

it("keeps the paid writer's price when the judge is switched to the free key and back", async () => {
  const lines = (_: URLSearchParams, init: RequestInit) => {
    const asked = JSON.parse(String(init.body));
    return price(500, { providers: [{ provider: asked.system1_provider, model: "", for: "judging", usd: 0.05 }, { provider: asked.verdict_provider, model: "", for: "writing", usd: asked.verdict_provider === "gemini" ? 0.14 : 0.2 }] });
  };
  setup({ "/api/estimate": lines });
  open("/run/run1");
  const writer = async () => within((await screen.findByText("gemini-3.8-flash")).closest("label")!);
  await (await writer()).findByText("$0.14");
  await userEvent.click(screen.getByLabelText(/Gemini, free key/));
  await userEvent.click(screen.getByLabelText("200"));
  await (await writer()).findByText("Free");
  await userEvent.click(screen.getByLabelText(/^Jev/));
  expect(await (await writer()).findByText("$0.14")).toBeTruthy();
});

it("waits for a new price when a refocus is priced, canceled and priced again", async () => {
  let answer: () => unknown = () => price(90);
  const calls = serve({ "/api/result/ChIJcafe": result(), "/api/result/ChIJcafe/reviews": page("google:a"), "/api/estimate": () => answer(), "/api/result/ChIJcafe/refocus": () => new Promise(() => {}) });
  open("/brief/ChIJcafe");
  await userEvent.type(await screen.findByLabelText("What are you going there for?"), "A birthday");
  await userEvent.click(screen.getByRole("button", { name: "Price a brief for this visit" }));
  await screen.findByText(/about 2 minutes/);
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  answer = () => new Promise(() => {});
  await userEvent.click(screen.getByRole("button", { name: "Price a brief for this visit" }));
  await userEvent.type(screen.getByLabelText("Grok API key"), "k{Enter}");
  expect(screen.getByRole("button", { name: "Write a brief for this visit" })).toHaveProperty("disabled", true);
  expect(calls.some((c) => c.path.endsWith("/refocus"))).toBe(false);
});

// --- the brief --------------------------------------------------------------------
it("offers the public address by hand when a private brief's link cannot be copied", async () => {
  vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { clipboard: undefined }));
  serve({ "/api/result/ChIJcafe": result(), "/api/job/run1": job({ stage: "done", focused_report: result(), focused_brief: brief({ is_public_brief: false, visit_purpose: "A birthday" }) }), "/api/result/ChIJcafe/reviews": page() });
  open("/brief/ChIJcafe?job=run1");
  await userEvent.click(await screen.findByRole("button", { name: "Share public brief" }));
  expect((await screen.findByLabelText<HTMLInputElement>("Copy this link")).value).toBe(`${window.location.origin}/brief/ChIJcafe`);
  expect(document.body.textContent).not.toContain("address bar");
});

it("says on the public brief what it was written without", async () => {
  serve({ "/api/result/ChIJcafe": result({ warnings: ["Yelp could not be read."], reddit: null }), "/api/result/ChIJcafe/reviews": page() });
  open("/brief/ChIJcafe");
  expect(await screen.findByText(/Yelp could not be read/)).toBeTruthy();
  expect(screen.getByText("Reddit could not be searched for this brief.")).toBeTruthy();
  expect(screen.queryByText(/No threads about this business/)).toBeNull();
});

it("tells only the visitor who paid about an open Pangram check and the writer's bill", async () => {
  const shared = result({ warnings: ["Pangram stopped answering."] });
  const done = job({ stage: "done", result: shared, warnings: ["Pangram stopped answering.", "Grok was asked twice."], pangram_resume_token: "RECEIPT", pangram_check: { status: "submitted", usd: 0.4 } });
  serve({ "/api/job/run1": done, "/api/result/ChIJcafe": shared, "/api/result/ChIJcafe/reviews": page("google:a") });
  open("/run/run1");
  expect(await screen.findByText("Your Pangram check is still open.")).toBeTruthy();
  expect(screen.getByText(/Grok was asked twice/)).toBeTruthy();
  cleanup();
  openChecks.clear(); // another visitor
  open("/brief/ChIJcafe");
  expect(await screen.findByText(/Pangram stopped answering/)).toBeTruthy();
  expect(screen.queryByText(/still open|asked twice/)).toBeNull();
});

it("still says which site is missing on a brief written for one visit", async () => {
  serve({ "/api/result/ChIJcafe": result({ warnings: ["Yelp could not be read."] }), "/api/result/ChIJcafe/reviews": page("google:a"), "/api/estimate": price(90),
    "/api/result/ChIJcafe/refocus": { focused_brief: brief({ is_public_brief: false, visit_purpose: "A birthday" }), warnings: [] } });
  open("/brief/ChIJcafe");
  await userEvent.type(await screen.findByLabelText("What are you going there for?"), "A birthday");
  await userEvent.click(screen.getByRole("button", { name: "Price a brief for this visit" }));
  await screen.findByText(/about 2 minutes/);
  await userEvent.type(screen.getByLabelText("Grok API key"), "k{Enter}");
  await screen.findByText(/Written for “A birthday”/);
  expect(screen.getByText(/Yelp could not be read/)).toBeTruthy();
});

it("keeps ticked questions when the reviews behind one are read", async () => {
  serve({ "/api/result/ChIJcafe": result(), "/api/result/ChIJcafe/reviews": page("google:a") });
  open("/brief/ChIJcafe");
  await userEvent.click(await screen.findByRole("checkbox", { name: "Is it hot?" }));
  await userEvent.click(screen.getByRole("link", { name: "Read 1 review" }));
  await userEvent.click(await screen.findByRole("link", { name: "Back to brief" }));
  expect(await screen.findByRole("checkbox", { name: "Is it hot?" })).toHaveProperty("checked", true);
});

it("prices a refocus as an estimate and keeps the one being written across tabs", async () => {
  const slow = later<unknown>();
  const calls = serve({ "/api/result/ChIJcafe": result(), "/api/result/ChIJcafe/reviews": page("google:a"), "/api/estimate": price(90), "/api/result/ChIJcafe/refocus": () => slow.answer });
  open("/brief/ChIJcafe");
  await userEvent.type(await screen.findByLabelText("What are you going there for?"), "A birthday");
  await userEvent.click(screen.getByRole("button", { name: "Price a brief for this visit" }));
  expect(await screen.findByText(/about 2 minutes/)).toBeTruthy();
  expect(screen.getByText(/own reasoning has no limit/)).toBeTruthy();
  expect(screen.queryByText(/at most/)).toBeNull();
  await userEvent.type(screen.getByLabelText("Grok API key"), "k");
  await userEvent.click(screen.getByRole("button", { name: "Write a brief for this visit" }));
  await userEvent.click(screen.getByRole("link", { name: "Evidence" }));
  await screen.findByText("Text of google:a");
  await userEvent.click(screen.getByRole("link", { name: "Brief" }));
  expect(await screen.findByRole("button", { name: /^Writing/ })).toHaveProperty("disabled", true);
  expect(calls.filter((c) => c.path.endsWith("/refocus"))).toHaveLength(1);
  slow.give({ focused_brief: brief({ is_public_brief: false, visit_purpose: "A birthday" }), warnings: [] });
  expect(await screen.findByText(/Written for “A birthday”/)).toBeTruthy();
});

// --- evidence ---------------------------------------------------------------------
it("shows a private run its own charts and rating table", async () => {
  const { sources, numbers, evidence, warnings } = result();
  serve({ "/api/job/run1": job({ stage: "done", focused_brief: brief({ is_public_brief: false, visit_purpose: "A birthday" }), focused_report: { sources, numbers, evidence, warnings, reddit: [] } }), "/api/result/ChIJcafe/reviews": page("google:a") });
  open("/brief/ChIJcafe?job=run1&tab=evidence");
  expect(await screen.findByRole("heading", { name: "Reviews per week" })).toBeTruthy();
  expect(screen.getByText("Old praise.")).toBeTruthy();
});

it("opens each average of the rating table and leads to exactly its reviews", async () => {
  const base = result();
  const calls = serve({ "/api/result/ChIJcafe/reviews": page("google:a"), "/api/result/ChIJcafe": { ...base, evidence: { ...base.evidence, forensics_summary: {
    star_gap_1rev_minus_21plus: 1.1, account_depth_avg_stars: { "1": { n: 12, avg: 4.9 }, "21+": { n: 30, avg: 3.8 } } } } } });
  open("/brief/ChIJcafe?tab=evidence");
  const row = await screen.findByRole("button", { name: "Genuine, without 4 stars" });
  expect(row.getAttribute("aria-expanded")).toBe("false");
  await userEvent.click(row);
  await userEvent.click(screen.getByRole("link", { name: "2 with 2 stars" }));
  await waitFor(() => expect(Object.fromEntries(calls.filter((c) => c.path.endsWith("/reviews")).at(-1)!.query)).toMatchObject({ verdict: "genuine", stars: "2", fetch_bucket: "recent" }));
  expect(screen.getByText(/one review.*4\.9.*21 or more.*3\.8/)).toBeTruthy();
});

it("explains a label on hover as well as on click, with every signal the model gave", async () => {
  const scores = { confidence: 0.9, weight: 0.75, genuine: 0.95, balanced: 0.4, reports_problem: 0.8, specifics: 0.7, reviewer_credible: 0.6, surge: 0.1, solicited: 0.2, ai_written: 0.05, photo_matches_visit: 0.88 };
  serve({ "/api/result/ChIJcafe": result(), "/api/result/ChIJcafe/reviews": { ...page(), total: 1, results: [{ ...review("google:a"), scores }] } });
  open("/brief/ChIJcafe?tab=evidence");
  const tag = await screen.findByRole("button", { name: "Genuine, detailed" });
  await userEvent.hover(tag);
  const why = await screen.findByRole("group", { name: "Why this label" });
  for (const share of ["95%", "40%", "80%", "75%", "88%"]) expect(within(why).getByText(share)).toBeTruthy();
  expect(document.activeElement).not.toBe(why);
  await userEvent.unhover(tag);
  await waitFor(() => expect(screen.queryByRole("group", { name: "Why this label" })).toBeNull());
  await userEvent.hover(tag);
  await screen.findByRole("group", { name: "Why this label" });
  await userEvent.click(tag); // keeps it open
  await userEvent.unhover(tag);
  await new Promise((r) => setTimeout(r, 350));
  expect(document.activeElement).toBe(screen.getByRole("group", { name: "Why this label" }));
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("group", { name: "Why this label" })).toBeNull();
});

it("stays closed after Escape, wherever the mouse rests", async () => {
  serve({ "/api/result/ChIJcafe": result(), "/api/result/ChIJcafe/reviews": page("google:a") });
  open("/brief/ChIJcafe?tab=evidence");
  const tag = await screen.findByRole("button", { name: "Genuine, detailed" });
  await userEvent.hover(tag);
  await userEvent.hover(await screen.findByRole("group", { name: "Why this label" }));
  await userEvent.keyboard("{Escape}");
  await new Promise((r) => setTimeout(r, 300));
  expect(tag.getAttribute("aria-expanded")).toBe("false");
});

it("says that a review from the low-star sample does not count toward the rating", async () => {
  const scores = { confidence: 0.9, weight: 0.75, genuine: 0.95, balanced: 0.4, reports_problem: 0.8, specifics: 0.7, reviewer_credible: 0.6, surge: 0.1, solicited: 0.2, ai_written: 0.05 };
  serve({ "/api/result/ChIJcafe": result(), "/api/result/ChIJcafe/reviews": { ...page(), total: 1, results: [{ ...review("google:a"), scores, fetch_bucket: "low_star" }] } });
  open("/brief/ChIJcafe?tab=evidence");
  await userEvent.click(await screen.findByRole("button", { name: "Genuine, detailed" }));
  const why = within(screen.getByRole("group", { name: "Why this label" }));
  expect(why.getByText("Model trust weight")).toBeTruthy();
  expect(why.getByText(/the averages and the rating leave it out/)).toBeTruthy();
});
