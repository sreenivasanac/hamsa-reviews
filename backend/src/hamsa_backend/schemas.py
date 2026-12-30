"""API input, the decision brief the verdict model writes, and the brief a visitor receives."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from . import config as c

Source = Literal["google", "yelp", "tripadvisor", "trustpilot"]
System1Provider = Literal["jev", "gemini"]
VerdictProvider = Literal["grok", "gemini", "openai", "claude"]
GeminiTier = Literal["free", "paid"]
VerdictTier = Literal["recommended", "proceed_with_precautions", "high_risk", "not_enough_evidence"]
ReviewVerdict = Literal["genuine_detailed", "genuine_brief", "ai_generated", "staff_solicited", "generic", "empty", "suspicious", "unscored"]
Purpose = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]


class Request(BaseModel):
    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True)


# --- requests -------------------------------------------------------------------
class Pick(Request):
    id: str = Field(max_length=250)
    name: str | None = Field(None, max_length=300)
    address: str | None = Field(None, max_length=300)


class PlaceRequest(Request):
    q: str | None = Field(None, max_length=2_000, description="A pasted link, id or domain")
    pick: Pick | None = None
    st: str | None = Field(None, max_length=36, description="Autocomplete session token")


class SourceChoice(Request):
    source: Source
    id: str = Field(max_length=250)
    reviews: int | None = Field(None, ge=0)


class RunOptions(Request):
    per_site: Literal[100, 200, 500, 1500] = c.PER_SITE_DEFAULT
    system1_provider: System1Provider = "jev"
    gemini_tier: GeminiTier = "free"
    photo_pixel_check: bool = False
    use_pangram: bool = False
    verdict_provider: VerdictProvider = "grok"
    verdict_model: str | None = Field(None, max_length=60)


class Sample(Request):
    """Averages over the first reviews read, which size the estimate."""

    pangram_units_per_review: float = Field(c.SAMPLE_DEFAULTS["pangram_units_per_review"], ge=0, le=50)
    long_share: float = Field(c.SAMPLE_DEFAULTS["long_share"], ge=0, le=1)
    images_per_review: float = Field(c.SAMPLE_DEFAULTS["images_per_review"], ge=0, le=c.IMAGES_PER_REVIEW)


class EstimateRequest(RunOptions):
    """The price of a run, or with `place_key` of asking a stored brief again for one purpose (`job`: a private run's own evidence).

    The two never mix: with `place_key`, the fields only a run has are refused."""

    job: str | None = Field(None, max_length=32)
    place_key: str | None = Field(None, max_length=250)
    sources: list[SourceChoice] = Field(default_factory=list, max_length=4)
    sample: Sample | None = Field(None, description="Only for a price without a job; a job uses what the server read itself")


RUN_ONLY = frozenset({"sources", "sample", "per_site", "system1_provider", "photo_pixel_check", "use_pangram"})  # what a refocus has no use for


class Keys(Request):
    """A visitor's own keys. They live in this object for one run and are never stored, logged or returned."""

    jev: SecretStr | None = None
    gemini: SecretStr | None = None
    grok: SecretStr | None = None
    openai: SecretStr | None = None
    claude: SecretStr | None = None
    pangram: SecretStr | None = None

    def get(self, name: str) -> str | None:
        secret = getattr(self, name)
        return (secret.get_secret_value().strip() or None) if secret else None


class AnalyzeRequest(RunOptions):
    job: str = Field(max_length=32)
    sources: list[SourceChoice] = Field(min_length=1, max_length=4)
    keys: Keys
    visit_purpose: Purpose | None = None
    pangram_resume_token: str | None = Field(None, max_length=100)
    place_key: None = Field(None, description="Refused: a stored brief is asked again through /api/result/{key}/refocus")


class RefocusRequest(Request):
    job: str | None = Field(None, max_length=32, description="The visitor's own private run, to read its evidence")
    visit_purpose: Purpose
    verdict_provider: VerdictProvider = "grok"
    verdict_model: str | None = Field(None, max_length=60)
    keys: Keys


class BalanceRequest(Request):
    key: SecretStr
    estimate_usd: float = Field(0, ge=0)


# --- what the verdict model writes ----------------------------------------------
class DraftProblem(BaseModel):
    problem: str = Field(description="Short name of the problem")
    detail: str = Field(description="What happened to customers, in one or two sentences")
    severity: Literal["high", "medium", "low"]
    how_often: str = Field(description="For example 'about 1 in 8 genuine reviews'")
    supporting_review_ids: list[str]
    reddit_urls: list[str] = Field(default_factory=list)


class DraftQuestion(BaseModel):
    question: str = Field(description="Something the visitor can ask the business before committing")
    why: str = Field(description="The complaint behind it, in one sentence")
    supporting_review_ids: list[str]


class DraftCaveat(BaseModel):
    caveat: str
    supporting_review_ids: list[str]


class DraftStrength(BaseModel):
    strength: str
    supporting_review_ids: list[str]


class BriefDraft(BaseModel):
    """The JSON object asked of every verdict provider. Review ids are short aliases, resolved after the call."""

    headline_recommendation: str = Field(description="A few words, for example 'Proceed with precautions'")
    verdict_tier: VerdictTier
    summary: str
    calibrated_rating: float = Field(ge=1, le=5)
    calibrated_rating_reason: str
    problems_to_watch: list[DraftProblem]
    questions_to_ask: list[DraftQuestion]
    hidden_caveats_in_positive_reviews: list[DraftCaveat]
    strengths: list[DraftStrength]
    genuine_photo_strip: list[str] = Field(default_factory=list)
    who_it_suits: str | None = None
    source_comparison: str | None = None
    community_notes: str | None = Field(None, description="What Reddit adds, or null")


# --- the brief ------------------------------------------------------------------
class Problem(DraftProblem):
    recency: Literal["last_6_months", "6_12_months", "older", "community_only"]
    latest_date: str | None


class PhotoRef(BaseModel):
    photo_id: str
    review_id: str


class DecisionBrief(BaseModel):
    headline_recommendation: str
    verdict_tier: VerdictTier
    summary: str
    calibrated_rating: float
    calibrated_rating_reason: str
    listed_rating: float | None
    noise_removed_note: str
    problems_to_watch: list[Problem]
    questions_to_ask: list[DraftQuestion]
    hidden_caveats_in_positive_reviews: list[DraftCaveat]
    strengths: list[DraftStrength]
    genuine_photo_strip: list[PhotoRef]
    who_it_suits: str | None
    source_comparison: str | None
    community_notes: str | None
    visit_purpose: str | None
    is_public_brief: bool
    verdict_provider: str
    verdict_model: str
