/** Names, choices and wording in one place. Prices and limits always come from the server. */
import type { JudgeChoice, ReviewVerdict, Source, VerdictProvider, VerdictTier } from "./api";

export const APP_NAME = "Hamsa Reviews";
export const SITE_TITLE = `${APP_NAME}: see what real customers ran into`;
export const SITE_HOST = "reviews.pragnyalabs.com";
/** The site's id in Umami, filled in when it is registered at the first deploy. Empty means no analytics are loaded at all. */
const UMAMI_SITE = "";
/** Only the live site counts its visits; VITE_UMAMI_WEBSITE_ID switches counting on in a test build. */
export const UMAMI_WEBSITE_ID: string = import.meta.env.VITE_UMAMI_WEBSITE_ID ?? (location.hostname === SITE_HOST ? UMAMI_SITE : "");
export const RUN_KEPT = "3 hours";
export const RECONNECT_SECONDS = 5;
export const DIRECTORY_PAGE = 10;
export const REVIEW_PAGE = 20;
export const MAX_IDS = 50;
export const MAX_IDS_CHARS = 2000;

export const SOURCES: Record<Source, string> = { google: "Google Maps", yelp: "Yelp", tripadvisor: "Tripadvisor", trustpilot: "Trustpilot" };
export const SOURCE_SHORT: Record<Source, string> = { ...SOURCES, google: "Google" };

export const TIERS: Record<VerdictTier, { label: string; tone: "" | "go" | "caution" | "stop" }> = {
  recommended: { label: "Recommended", tone: "go" },
  proceed_with_precautions: { label: "Proceed with precautions", tone: "caution" },
  high_risk: { label: "High risk", tone: "stop" },
  not_enough_evidence: { label: "Not enough evidence", tone: "" },
};

export const REVIEW_LABELS: Record<ReviewVerdict, string> = {
  genuine_detailed: "Genuine, detailed", genuine_brief: "Genuine, brief", staff_solicited: "Asked for by staff", ai_generated: "Written by AI",
  generic: "Generic", empty: "No text", suspicious: "Suspicious", unscored: "Not judged",
};

export const PER_SITE = [100, 200, 500, 1500] as const;

export const JUDGES: { id: JudgeChoice; name: string; about: string }[] = [
  { id: "jev", name: "Jev", about: "jev-1.16.0. Fast and accurate; under a minute." },
  { id: "gemini_paid", name: "Gemini, paid key", about: "gemini-decision-2. Lets the least noise through." },
  { id: "gemini_free", name: "Gemini, free key", about: "gemini-decision-2. Limited to 50,000 tokens a minute, so slow." },
];
export const WRITERS: { id: VerdictProvider; name: string; model: string }[] = [
  { id: "grok", name: "Grok", model: "grok-4.7" },
  { id: "gemini", name: "Gemini", model: "gemini-3.8-flash" },
  { id: "openai", name: "OpenAI", model: "gpt-5.4-mini" },
  { id: "claude", name: "Claude", model: "claude-sonnet-4-6" },
];
export const PROVIDERS = { jev: "Jev", gemini: "Gemini", grok: "Grok", openai: "OpenAI", claude: "Claude", pangram: "Pangram" } as const;

export const DISCLAIMER = "Judgments come from AI models reading public reviews. They are not proof of fraud.";
