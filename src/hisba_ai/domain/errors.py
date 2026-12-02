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


class UpstreamError(HisbaAiError):
    """hisba-main is unreachable or answered with an unexpected error."""


class PromotionNotFoundError(HisbaAiError):
    """hisba-main knows no promotion with this id."""


class ExplanationError(HisbaAiError):
    """The language model could not word the answer; callers fall back to template text."""


class DeliveryError(HisbaAiError):
    """The report could not be delivered (mail server down, rejected, misconfigured)."""
