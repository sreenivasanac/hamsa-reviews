"""Errors whose text may be shown to a visitor. None of them ever carries a key or an upstream response body."""


class UserError(Exception):
    """A problem the visitor can fix or should be told about; the message is shown to them as is."""

    status = 400

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        if status:
            self.status = status


class DailyCapExceeded(UserError):
    status = 429


class SourceFetchError(Exception):
    """A review site did not answer properly. Never to be read as "this business has no reviews"."""


class EmptyListing(SourceFetchError):
    """The site answered, but with no reviews and no word on how many there are."""


class ProviderError(UserError):
    """A model provider refused or failed a call made with the visitor's key."""

    status = 502
    upstream_status: int | None = None
