"""Stand-in extractor when no vision model is configured (e.g. no API key).

The service still starts: QR and manual checks need no model, and the photo flow falls back to
a QR code on the label when there is one.
"""

from collections.abc import Sequence

from hisba_ai.domain.errors import ExtractionError
from hisba_ai.domain.ports import Extraction, PreparedImage


class UnavailableExtractor:
    def __init__(self, reason: str) -> None:
        self._reason = reason

    async def extract(self, image: PreparedImage, *, known_sites: Sequence[str]) -> Extraction:
        raise ExtractionError(f"vision model is not configured: {self._reason}")
