"""Domain errors. The API maps each one to an HTTP status in one place."""


class HisbaAiError(Exception):
    """Base class for expected, user-facing failures."""


class ImageRejectedError(HisbaAiError):
    """The image cannot be used (not an image, too small, too large)."""


class NotAPromotionError(HisbaAiError):
    """The photo shows no price tag, banner or product page."""


class UnsupportedCodeError(HisbaAiError):
    """The scanned code does not point to a site we track."""


class ExtractionError(HisbaAiError):
    """The vision model failed or returned something unusable."""


class ExtractionRateLimitedError(ExtractionError):
    """The vision model refused because of a rate limit or an exhausted quota."""


class UpstreamError(HisbaAiError):
    """hisba-main is unreachable or answered with an unexpected error."""
