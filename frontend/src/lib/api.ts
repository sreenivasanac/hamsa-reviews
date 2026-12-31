/** Types of the backend's answers and one function per endpoint. Keys only ever travel in a POST body. */
export type Source = "google" | "yelp" | "tripadvisor" | "trustpilot";
export type VerdictTier = "recommended" | "proceed_with_precautions" | "high_risk" | "not_enough_evidence";
export type ReviewVerdict = "genuine_detailed" | "genuine_brief" | "ai_generated" | "staff_solicited" | "generic" | "empty" | "suspicious" | "unscored";
export type VerdictProvider = "grok" | "gemini" | "openai" | "claude";
export type KeyName = VerdictProvider | "jev" | "pangram";
export type Keys = Partial<Record<KeyName, string>>;
export type JudgeChoice = "jev" | "gemini_paid" | "gemini_free";

export interface Listing {
  source: Source; id: string; name: string | null; address: string | null; rating: number | null; reviews: number | null;
  link: string | null; selected: boolean; why: string | null;
}
export interface Place { name: string | null; address: string | null; city: string | null; category: string | null; link: string | null }
export interface Card {
  place_key: string; name: string; city: string | null; category: string | null; verdict_tier: VerdictTier; headline_recommendation: string;
  listed_rating: number | null; calibrated_rating: number; inflation_gap: number | null; generated_at: string;
}
export interface Paged<T> { results: T[]; total: number; page: number; page_size: number }
export interface Directory extends Paged<Card> { facets: { cities: string[]; categories: string[] } }

export interface Problem {
  problem: string; detail: string; severity: "high" | "medium" | "low"; how_often: string; supporting_review_ids: string[]; reddit_urls: string[];
  recency: "last_6_months" | "6_12_months" | "older" | "community_only"; latest_date: string | null;
}
export interface Brief {
  headline_recommendation: string; verdict_tier: VerdictTier; summary: string; calibrated_rating: number; calibrated_rating_reason: string; listed_rating: number | null;
  problems_to_watch: Problem[];
  questions_to_ask: { question: string; why: string; supporting_review_ids: string[] }[];
  hidden_caveats_in_positive_reviews: { caveat: string; supporting_review_ids: string[] }[];
  strengths: { strength: string; supporting_review_ids: string[] }[];
  genuine_photo_strip: { photo_id: string; review_id: string }[];
  who_it_suits: string | null; source_comparison: string | null; community_notes: string | null;
  visit_purpose: string | null; is_public_brief: boolean; verdict_provider: VerdictProvider; verdict_model: string;
}
export interface Numbers {
  listed_rating: number | null; reviews_total: number; genuine_count: number; noise_filtered_count: number; unscored_count: number;
  /** Everything read and filtered, the targeted low-star reviews included. The counts above are of the newest-first sample the averages use. */
  read_total: number; filtered_total: number; targeted_low_star_reviews_read: number;
  verdict_counts: Partial<Record<ReviewVerdict, number>>; judge_model?: string;
}
type Stars = Record<"1" | "2" | "3" | "4" | "5", number>;
export interface Evidence {
  timeline_weekly: { week: string; source: Source; reviews: number; genuine: number; filtered: number }[];
  star_distribution: { all: Stars; genuine: Stars };
  rating_transparency: {
    all_reviews: number | null; genuine_only: number | null; weighted: number | null; genuine_without_4_star: number | null; photo_backed_genuine: number | null; photo_backed_count?: number;
    per_source: Partial<Record<Source, { listed: number | null; reviews: number; genuine: number; genuine_only: number | null }>>;
  };
  forensics_summary: {
    sources?: Partial<Record<Source, { typical_week_count: number | null }>>; four_star_share?: number | null; batch_10min_reviews?: number;
    star_gap_1rev_minus_21plus?: number | null; account_depth_avg_stars?: Record<string, { n: number; avg: number | null }>;
    co_reviewed_businesses?: { place: string; shared_reviewers: number }[];
  };
}
export interface RedditPost { id: string; title: string; url: string | null; subreddit: string | null; content_state: "full_text" | "title_only" }
export interface Result {
  place_key: string; generated_at: string; place: Place; brief: Brief; numbers: Numbers; evidence: Evidence; warnings: string[];
  reddit: RedditPost[] | null; // null: the search failed
  sources: (Listing & { reviews_read: number })[];
}
/** What the Evidence tab is made of, the same for a public brief and a private run. */
export type Report = Pick<Result, "sources" | "numbers" | "evidence" | "reddit" | "warnings">;

export type Stage = "matching" | "ready" | "working" | "done" | "error";
/** A check that was sent and can still be collected. `pending`: Pangram never confirmed it. `unavailable`: the last key could not open it. */
export interface PangramCheck { status: "submitted" | "pending" | "unavailable"; usd: number }
export interface Job {
  job_id: string; place_key: string; stage: Stage; label: string; done: number; total: number; error: string | null; place: Place; sources: Listing[];
  searching: Source[]; unsearched: Source[]; sample: { long_share: number } | null; warnings: string[]; result: Result | null; focused_brief: Brief | null; focused_report: Report | null;
  pangram_resume_token: string | null; pangram_check: PangramCheck | null;
}
export interface RunOptions {
  per_site: number; system1_provider: "jev" | "gemini"; gemini_tier: "free" | "paid"; photo_pixel_check: boolean; use_pangram: boolean; verdict_provider: VerdictProvider;
}
export type Choice = Pick<Listing, "source" | "id" | "reviews">;
export interface PriceLine { provider: KeyName; model: string; for: string; usd: number; max_usd?: number; note?: string; reviews?: number }
export interface Estimate { providers: PriceLine[]; total_usd: number; max_total_usd: number; reviews: number; seconds: number; warnings: string[] }

export interface Review {
  id: string; source: Source; date: string | null; stars: number; title: string | null; text: string | null; verdict: ReviewVerdict; link: string | null; fetch_bucket: "recent" | "low_star" | null;
  author: { name: string | null; id: string | null; url: string | null; reviews: number | null } | null;
  photos: { photo_id?: string | null }[] | null;
  owner_reply: { text: string | null; date: string | null } | null;
  forensics: { week_review_count?: number; typical_week_count?: number | null; reviews_within_10min?: number } | null;
  scores: { confidence: number | null; specifics: number; reviewer_credible: number; surge: number; solicited: number; ai_written: number; genuine: number; balanced: number; reports_problem: number; weight: number; photo_matches_visit?: number } | null;
  pangram: { fraction_ai?: number | null; short_text_caveat?: string | null } | null;
}
export interface Reviewer {
  id: string; name: string | null; contributions: Record<string, number | null> | null;
  reviews: { place: string | null; type: string | null; stars: number | null; when: string | null; iso_date: string | null; snippet: string | null; link: string | null }[];
}
export type PlaceBody = { q: string } | { pick: { id: string; name?: string | null; address?: string | null }; st?: string };

export class ApiError extends Error {
  /** `status` 0 means the server was never reached. */
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function call<T>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      signal, ...(body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
    });
  } catch (e) {
    if (signal?.aborted) throw e;
    throw new ApiError("The server could not be reached. Check your connection and try again.", 0);
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || data === null) {
    const busy = response.status === 503 || (response.status === 429 && !data?.error);
    throw new ApiError(data?.error ?? (busy ? "Too many requests at once. Wait a few seconds and try again." : "Something went wrong on the server. Try again."), response.status);
  }
  return data as T;
}

const query = (params: Record<string, string | number | null | undefined>) => {
  const kept = Object.entries(params).filter(([, v]) => v !== "" && v !== null && v !== undefined).map(([k, v]) => [k, String(v)]);
  return kept.length ? `?${new URLSearchParams(kept)}` : "";
};
const id = encodeURIComponent;

export const api = {
  health: (signal?: AbortSignal) => call<{ treg_remaining: number }>("/health", undefined, signal),
  suggest: (q: string, near: string, st: string, signal?: AbortSignal) => call<{ results: Listing[] }>(`/suggest${query({ q, near, st })}`, undefined, signal),
  directory: (params: Record<string, string | number>, signal?: AbortSignal) => call<Directory>(`/directory${query(params)}`, undefined, signal),
  recent: (signal?: AbortSignal) => call<Directory>("/recent?page_size=3", undefined, signal),
  place: (body: PlaceBody) => call<Job>("/place", body),
  job: (job: string, signal?: AbortSignal) => call<Job>(`/job/${id(job)}`, undefined, signal),
  jobEvents: (job: string) => `/api/job/${id(job)}/events`,
  estimate: (body: Partial<RunOptions> & { job?: string; sources?: Choice[]; place_key?: string }, signal?: AbortSignal) => call<Estimate>("/estimate", body, signal),
  balance: (key: string, estimate_usd: number, signal?: AbortSignal) =>
    call<{ available_balance_usd: number; sufficient_for_estimate: boolean }>("/pangram/balance", { key, estimate_usd }, signal),
  analyze: (body: RunOptions & { job: string; sources: Choice[]; keys: Keys; visit_purpose?: string; pangram_resume_token?: string }) => call<Job>("/analyze", body),
  result: (key: string, signal?: AbortSignal) => call<Result>(`/result/${id(key)}`, undefined, signal),
  reviews: (key: string, params: Record<string, string | number | null | undefined>, signal?: AbortSignal) => call<Paged<Review>>(`/result/${id(key)}/reviews${query(params)}`, undefined, signal),
  refocus: (key: string, body: { job?: string; visit_purpose: string; verdict_provider: VerdictProvider; keys: Keys }) =>
    call<{ focused_brief: Brief; warnings: string[] }>(`/result/${id(key)}/refocus`, body),
  reviewer: (reviewer: string, signal?: AbortSignal) => call<Reviewer>(`/reviewer${query({ source: "google", id: reviewer })}`, undefined, signal),
  photo: (photo: string) => `/api/photos/${id(photo)}`,
};
