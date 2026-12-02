"""``ClaimExtractor`` that asks a second vision model when the first one cannot be trusted.

Typical setup: Gemini (free tier) first, Claude Haiku (paid) only when Gemini is rate limited,
down, or unsure about the numbers. Not a promotion (``NotAPromotionError``) is a real answer,
not a failure, so it is never retried on the second model.
"""

import logging
from collections.abc import Sequence

from hisba_ai.domain.errors import ExtractionError
from hisba_ai.domain.ports import ClaimExtractor, Extraction, PreparedImage

logger = logging.getLogger(__name__)


class FallbackClaimExtractor:
    def __init__(
        self, primary: ClaimExtractor, fallback: ClaimExtractor, *, min_confidence: float
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self._min_confidence = min_confidence

    async def extract(self, image: PreparedImage, *, known_sites: Sequence[str]) -> Extraction:
        try:
            first = await self._primary.extract(image, known_sites=known_sites)
        except ExtractionError as e:
            logger.warning("primary vision model failed, using fallback: %s", e)
            return await self._fallback.extract(image, known_sites=known_sites)

        if first.confidence >= self._min_confidence:
            return first
        logger.info(
            "primary vision model unsure confidence=%.2f, asking fallback", first.confidence
        )
        try:
            second = await self._fallback.extract(image, known_sites=known_sites)
        except ExtractionError as e:  # the unsure answer is still better than none
            logger.warning("fallback vision model failed, keeping primary result: %s", e)
            return first
        return second if second.confidence > first.confidence else first
