"""Every endpoint, model id, limit, price and label in one place, plus the server's runtime settings."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

APP_NAME = "Hamsa Reviews"
SITE_URL = "https://reviews.pragnyalabs.com"
SITE_TITLE = "Hamsa Reviews: see what real customers ran into"
SITE_DESCRIPTION = "Look up a local business and read what its genuine reviews warn about, the rating they support and what to ask before you commit."
SCHEMA_VERSION = 3
REPO_ROOT = Path(__file__).resolve().parents[3]

# --- models (pinned; `jev-latest` still resolves to jev-1.14.0) -----------------
JEV_BASE = "https://api.typesafe.ai/v1"
JEV_MODEL = "jev-1.16.0"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_DECISION_MODEL = "gemini-decision-2"
PANGRAM_MODEL = "pangram-4.2"
VERDICT_BASES = {
    "grok": "https://api.x.ai/v1",
    "openai": "https://api.openai.com/v1",
    "claude": "https://api.anthropic.com/v1",
    "gemini": GEMINI_BASE,
}
VERDICT_DEFAULTS = {
    "grok": "grok-4.7",
    "gemini": "gemini-3.8-flash",
    "openai": "gpt-5.4-mini",
    "claude": "claude-sonnet-4-6",
}
ANTHROPIC_VERSION = "2023-06-01"
PROVIDER_LABELS = {"jev": "Jev", "gemini": "Gemini", "grok": "Grok", "openai": "OpenAI", "claude": "Claude", "pangram": "Pangram"}

# --- pricing: what a visitor's key is billed (USD) ------------------------------
# (input, output) per 1M tokens. Gemini rates are the ones in force from 2027-01-01.
VERDICT_PRICES = {
    "grok": {"grok-4.7": (2.00, 6.00)},
    "gemini": {"gemini-3.8-flash": (1.50, 7.50), "gemini-3.5-flash-lite": (0.30, 2.50)},
    "openai": {"gpt-5.4-mini": (0.75, 4.50)},
    "claude": {"claude-sonnet-4-6": (3.00, 15.00)},
}
JEV_USD_PER_MTOK = 0.042
GEMINI_DECISION_USD_PER_MTOK = 0.10
PANGRAM_USD_PER_UNIT = 0.04  # bulk price per started 100 words

# Measured in docs/phase1_experiments.md (157 gold reviews and the 579-review Nissan run).
JEV_TOKENS_PER_REVIEW = 2_640
GEMINI_TOKENS_PER_REVIEW = 2_540
GEMINI_TOKENS_PER_IMAGE = 256  # at resolution "low"
JEV_SECONDS_PER_REVIEW = 0.041
GEMINI_PAID_SECONDS_PER_REVIEW = 0.06
RELEVANCE_TOKENS_PER_POST = 700
VERDICT_BASE_TOKENS = 8_000  # instructions, numbers and up to 5 Reddit threads
VERDICT_TOKENS_PER_REVIEW = 175
VERDICT_OUTPUT_TOKENS = 7_000  # typical, reasoning included
VERDICT_MAX_OUTPUT_TOKENS = 16_000  # sent as the limit of every request, and priced into the shown maximum
VERDICT_UNCAPPED_REASONING = {"grok"}  # xAI's limit covers the visible answer only
VERDICT_SECONDS = 120
VERDICT_ATTEMPTS = 2  # requests a brief may take on the visitor's key, whether an answer was lost or unusable
VERDICT_TIMEOUT_SECONDS = 420
GENUINE_SHARE_ESTIMATE = 0.55
SAMPLE_DEFAULTS = {"pangram_units_per_review": 0.8, "long_share": 0.45, "images_per_review": 0.2}

# --- server-paid sources (treg + Google Places) ---------------------------------
TREG_URL = "https://treg.to/call"
PLACES_URL = "https://places.googleapis.com/v1"
PLACES_FIELDS = (
    "id,displayName,formattedAddress,nationalPhoneNumber,websiteUri,location,rating,userRatingCount,"
    "googleMapsUri,primaryTypeDisplayName,addressComponents"
)
EP = {
    "google_search": "crawl4ai.google.serp.maps",
    "google_reviews": "litescrape.google.maps.reviews",
    "google_reviewer": "litescrape.google.maps.contributor_reviews",
    "yelp_search": "litescrape.yelp.business.search",
    "yelp_reviews": "litescrape.yelp.business.reviews",
    "yelp_fallback": "crawl4ai.yelp.business.reviews",
    "tripadvisor_search": "litescrape.tripadvisor.search.general",
    "tripadvisor_reviews": "litescrape.tripadvisor.business.reviews",
    "trustpilot_reviews": "crawl4ai.trustpilot.business.reviews",
    "reddit_search": "crawl4ai.reddit.search.posts",
    "reddit_post": "tikhub.reddit-app-fetch-post-details",
    "reddit_comments": "crawl4ai.reddit.post.comments",
}
TREG_PRICES = {  # USD per call, paid by the server
    "google_search": 0.00028, "google_reviews": 0.00015, "google_reviewer": 0.00015, "yelp_search": 0.00015,
    "yelp_reviews": 0.00015, "yelp_fallback": 0.00014, "tripadvisor_search": 0.00015, "tripadvisor_reviews": 0.00015,
    "trustpilot_reviews": 0.00135, "reddit_search": 0.0009, "reddit_post": 0.001, "reddit_comments": 0.0009,
}
SOURCES = {"google": "Google Maps", "yelp": "Yelp", "tripadvisor": "Tripadvisor", "trustpilot": "Trustpilot"}

GOOGLE_SORT_RECENT, GOOGLE_SORT_LOW = "newestFirst", "ratingLow"
YELP_SORT_RECENT, YELP_SORT_LOW = "date_desc", "rating_asc"
TRIPADVISOR_SORT = "recent"
GOOGLE_FIRST_PAGE, GOOGLE_NEXT_PAGE = 100, 20
YELP_PAGE_SIZE = 49
TRIPADVISOR_PAGE_SIZE = 20  # num=50 is rejected with HTTP 400 whatever the catalog says
TRUSTPILOT_PAGE_SIZE = 20

PER_SITE_CHOICES = (100, 200, 500, 1500)
PER_SITE_DEFAULT = 500
TOTAL_REVIEW_CAP = 1500
SOURCE_MAX_REVIEWS = {"trustpilot": 200}  # 9x the price of the other sites per page
PROBE_REVIEWS = 100
LOW_STAR_SOURCES = frozenset({"google", "yelp"})  # the others cannot list their lowest-rated reviews first
RECENCY_SHARE, LOW_STAR_SHARE = 0.80, 0.20
BLEND_THRESHOLD_REVIEWS = 300
LOW_STAR_MAX = 3  # the low-star slice stops where the site's lowest-first order reaches 4 stars
EARLY_END_SHARE = 0.9  # a last page before this share of the listed total was cut short

HISTORY_PER_PLACE, HISTORY_LIMIT, HISTORY_WORKERS = 40, 40, 6
SNIPPET_CHARS = 500
REDDIT_SEARCH_LIMIT, REDDIT_DETAIL_CAP, REDDIT_COMMENT_LIMIT = 15, 5, 15
REDDIT_BODY_CHARS, REDDIT_COMMENT_CHARS = 2_000, 400
RELEVANCE_THRESHOLD = 0.5
CACHE_SECONDS = 7 * 24 * 3600
SUGGEST_CACHE_SECONDS = 24 * 3600
SUGGEST_LIMIT, CANDIDATE_LIMIT = 6, 4

# Which extra site to read is routing, not judging: words of the listing's own category label.
TRIPADVISOR_CATEGORY_WORDS = frozenset(
    "hotel motel inn resort hostel lodge lodging restaurant cafe bistro diner steakhouse pizzeria bar pub brewery winery "
    "attraction museum park zoo aquarium theater tour landmark gallery beach garden".split()
)
TRUSTPILOT_CATEGORY_WORDS = frozenset(
    "service services dealer dealership insurance bank mover movers moving storage rental telecommunications contractor "
    "company agency store lender mortgage solar security roofing plumber courier".split()
)
NATIONAL_BRAND_REVIEWS = 2_000  # listed reviews from which a listing is described as company-wide volume

# --- links a visitor may paste --------------------------------------------------
GOOGLE_LINK_HOSTS = frozenset({"maps.app.goo.gl", "goo.gl", "g.co", "google.com", "www.google.com", "maps.google.com"})
REVIEW_SITE_SUFFIXES = frozenset(
    "com ca ie de fr es it nl be at ch se dk fi no pt in sg co.uk co.nz co.jp com.au com.br com.mx com.sg com.ph com.hk com.tr".split()
)
MAX_REDIRECT_HOPS = 4

# --- photos ---------------------------------------------------------------------
PHOTO_HOSTS = frozenset(
    {f"lh{n}.googleusercontent.com" for n in range(3, 7)}
    | {f"s3-media{n}.fl.yelpcdn.com" for n in range(5)}
    | {"dynamic-media-cdn.tripadvisor.com", "media-cdn.tripadvisor.com"}
)
PHOTO_MIME = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif", "image/avif": "avif"}
JUDGE_IMAGE_MIME = frozenset({"image/jpeg", "image/png", "image/webp"})  # what Gemini accepts
MAX_PHOTO_BYTES = 5_000_000
PHOTOS_PER_REVIEW, PHOTOS_PER_RUN, PHOTO_WORKERS = 4, 400, 8
PHOTO_STRIP_MAX = 8

# --- judging --------------------------------------------------------------------
JEV_WORKERS = 8
GEMINI_FREE_TPM_BUDGET = 46_000  # Google's free tier allows 50,000 input tokens a minute
GEMINI_FREE_WINDOW_SECONDS = 62.0
GEMINI_FREE_WORKERS, GEMINI_PAID_WORKERS = 2, 8
IMAGES_PER_REVIEW = 2
SCORING_TRIES = 6
MAX_UNSCORED_SHARE = 0.10  # more failed reviews than this and the run stops instead of skewing the numbers
PANGRAM_MIN_WORDS = 50
PANGRAM_SHORT_WORDS = 150  # Pangram itself calls its verdict on a shorter text less certain
PANGRAM_BUDGET_MARGIN = 1.25  # stops at this multiple of the estimate the visitor saw
PANGRAM_POLL_SECONDS, PANGRAM_TIMEOUT_SECONDS = 2.0, 1_800
GENUINE_VERDICTS = ("genuine_detailed", "genuine_brief")
UNSCORED = "unscored"

RECENT_MONTHS_DAYS, YEAR_DAYS = 183, 365
MIN_QUESTIONS, MAX_QUESTIONS, MAX_PROBLEMS = 3, 6, 8

# --- jobs and HTTP --------------------------------------------------------------
MAX_ACTIVE_JOBS = 4
MAX_REVIEW_ID_FILTER, MAX_REVIEW_ID_CHARS = 50, 120  # the reviews behind one claim of a brief
EVENT_QUEUE_SIZE = 256
JOB_TTL_SECONDS = 3 * 3600
MAX_BODY_BYTES = 32_768
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}


@dataclass(frozen=True)
class Settings:
    """What differs between production, local runs and tests. Never holds a visitor's key."""

    data_dir: Path = REPO_ROOT / "data"
    db_path: Path | None = None
    frontend_dist: Path = REPO_ROOT / "frontend" / "dist"
    treg_token: str | None = field(default=None, repr=False)
    treg_org: str | None = None
    places_key: str | None = field(default=None, repr=False)
    treg_daily_cap: int = 6_000
    places_daily_cap: int = 3_000
    retry_base_seconds: float = 1.0
    pangram_poll_seconds: float = PANGRAM_POLL_SECONDS

    @property
    def database(self) -> Path:
        return self.db_path or self.data_dir / "hamsa.db"

    @property
    def photo_dir(self) -> Path:
        return self.data_dir / "photos"

    @classmethod
    def from_env(cls) -> Settings:
        """Server configuration from the environment, then the repo's .env, then the signed-in treg CLI (local runs)."""
        names = ("TREG_TOKEN", "TREG_ORG", "GOOGLE_PLACES_API_KEY", "TREG_DAILY_CALL_CAP", "PLACES_DAILY_CALL_CAP", "HAMSA_DATA_DIR", "HAMSA_DB_PATH")
        env = {**_read_env_file(REPO_ROOT / ".env", names), **{k: os.environ[k] for k in names if os.environ.get(k)}}
        token, org = env.get("TREG_TOKEN"), env.get("TREG_ORG")
        cli = Path.home() / ".treg" / "config.json"
        if not token and cli.exists():
            saved = json.loads(cli.read_text())
            token = saved.get("token")
            org = org or saved.get("active_org")
        return cls(
            data_dir=Path(env.get("HAMSA_DATA_DIR") or REPO_ROOT / "data"),
            db_path=Path(env["HAMSA_DB_PATH"]) if env.get("HAMSA_DB_PATH") else None,
            treg_token=token,
            treg_org=org,
            places_key=env.get("GOOGLE_PLACES_API_KEY"),
            treg_daily_cap=int(env.get("TREG_DAILY_CALL_CAP", 6_000)),
            places_daily_cap=int(env.get("PLACES_DAILY_CALL_CAP", 3_000)),
        )


def _read_env_file(path: Path, names: tuple[str, ...]) -> dict[str, str]:
    """Only the server's own names are read: visitor-type keys in a developer's .env never reach the app."""
    if not path.exists():
        return {}
    pairs = (line.split("=", 1) for line in path.read_text().splitlines() if "=" in line and not line.lstrip().startswith("#"))
    return {k.strip(): v.strip().strip("\"'") for k, v in pairs if k.strip() in names and v.strip()}
