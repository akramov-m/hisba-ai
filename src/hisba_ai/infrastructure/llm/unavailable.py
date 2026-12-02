"""Stand-ins when no language model is configured (e.g. no API key).

The service still starts: QR and manual checks need no model, the photo flow falls back to a QR
code on the label when there is one, and promotion explanations fall back to template text.
"""

from collections.abc import Sequence

from hisba_ai.domain.errors import ExplanationError, ExtractionError
from hisba_ai.domain.ports import Explanation, ExplanationRequest, Extraction, PreparedImage


class UnavailableExtractor:
    def __init__(self, reason: str) -> None:
        self._reason = reason

    async def extract(self, image: PreparedImage, *, known_sites: Sequence[str]) -> Extraction:
        raise ExtractionError(f"vision model is not configured: {self._reason}")


class UnavailableExplainer:
    def __init__(self, reason: str) -> None:
        self._reason = reason

    async def explain(self, request: ExplanationRequest) -> Explanation:
        raise ExplanationError(f"language model is not configured: {self._reason}")
