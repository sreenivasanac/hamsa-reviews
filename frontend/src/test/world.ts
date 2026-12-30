/** A small server for component tests: answers by path, remembers every request, fails on one it does not know. */
import type { Brief, Job, Listing, Result, Review } from "@/lib/api";

export interface Call { path: string; query: URLSearchParams; body: string }

export function serve(routes: Record<string, unknown>) {
  const calls: Call[] = [];
  globalThis.fetch = (async (input: string, init?: RequestInit) => {
    const url = new URL(input, "http://test");
    calls.push({ path: url.pathname, query: url.searchParams, body: String(init?.body ?? "") });
    const answer = routes[url.pathname];
    if (answer === undefined) return new Response(JSON.stringify({ error: "Not here." }), { status: 404 });
    const found = await (typeof answer === "function" ? answer(url.searchParams, init) : answer);
    if (found instanceof Response) return found.clone();
    return new Response(JSON.stringify(found));
  }) as typeof fetch;
  return calls;
}

export const listing = (source: Listing["source"], id: string, more: Partial<Listing> = {}): Listing => ({ source, id, name: "Cafe", address: "1 Main St", rating: 4.5, reviews: 90, link: null, selected: false, why: null, ...more });

export const brief = (more: Partial<Brief> = {}): Brief => ({
  headline_recommendation: "Proceed with precautions", verdict_tier: "proceed_with_precautions", summary: "Mostly fine.", calibrated_rating: 3.7, calibrated_rating_reason: "Old praise.", listed_rating: 4.5,
  problems_to_watch: [{ problem: "Cold soup", detail: "Often.", severity: "high", how_often: "often", supporting_review_ids: ["google:a", "google:b"], reddit_urls: [], recency: "last_6_months", latest_date: "2026-11-01" }],
  questions_to_ask: [{ question: "Is it hot?", why: "It was not.", supporting_review_ids: ["google:a"] }], hidden_caveats_in_positive_reviews: [], strengths: [], genuine_photo_strip: [],
  who_it_suits: null, source_comparison: null, community_notes: null, visit_purpose: null, is_public_brief: true, verdict_provider: "grok", verdict_model: "grok-4.7", ...more,
});

export const review = (id: string): Review => ({ id, source: "google", date: "2026-11-01", stars: 2, title: null, text: `Text of ${id}`, verdict: "genuine_detailed", link: null, fetch_bucket: "recent", author: null, photos: null, owner_reply: null, forensics: null, scores: null, pangram: null });

const place = { name: "Cafe", address: "1 Main St", city: "Gilroy", category: "Cafe", link: null };
const stars = { "1": 0, "2": 2, "3": 0, "4": 0, "5": 1 };

export const result = (more: Partial<Result> = {}): Result => ({
  place_key: "ChIJcafe", generated_at: "2026-11-17T10:00:00+00:00", place, brief: brief(), reddit: [], warnings: [], sources: [{ ...listing("google", "ChIJcafe"), reviews_read: 3 }],
  numbers: { listed_rating: 4.5, reviews_total: 3, genuine_count: 2, noise_filtered_count: 1, unscored_count: 0, read_total: 3, filtered_total: 1, targeted_low_star_reviews_read: 0, verdict_counts: {}, judge_model: "jev-1.16.0" },
  evidence: { timeline_weekly: [], star_distribution: { all: stars, genuine: stars }, forensics_summary: {}, rating_transparency: { all_reviews: 3, genuine_only: 2, weighted: 2.5, genuine_without_4_star: 2, photo_backed_genuine: null, per_source: {} } }, ...more,
});

export const job = (more: Partial<Job> = {}): Job => ({
  job_id: "run1", place_key: "ChIJcafe", stage: "ready", label: "", done: 0, total: 0, error: null, place, sources: [listing("google", "ChIJcafe", { selected: true })], searching: [], unsearched: [], sample: null,
  warnings: [], result: null, focused_brief: null, focused_report: null, pangram_resume_token: null, pangram_check: null, ...more,
});
