"""Entry point: the user photographed a price tag, a promo banner or a product page."""

import hashlib
import logging
from collections.abc import Sequence
from dataclasses import replace

from hisba_ai.application.check_results import CheckRecorder
from hisba_ai.application.report import CheckReport
from hisba_ai.application.verify_promotion import VerifyPromotion
from hisba_ai.domain.claim import ClaimSource, PromotionClaim
from hisba_ai.domain.errors import ExtractionError, NotAPromotionError
from hisba_ai.domain.ports import (
    ClaimExtractor,
    CodeReader,
    ImagePreprocessor,
    LinkResolver,
)
from hisba_ai.domain.product import ProductRef

logger = logging.getLogger(__name__)


class CheckPhoto:
    """Codes first, AI second.

    A QR on the label identifies the product exactly and for free, so it always wins over the
    model's guess of brand and model. The model is still asked for the prices on the label,
    because only the photo shows what the shop advertised. If the model fails but a code was
    found, the check continues with the site's own prices instead of failing.
    """

    def __init__(
        self,
        *,
        preprocessor: ImagePreprocessor,
        codes: CodeReader,
        links: LinkResolver,
        extractor: ClaimExtractor,
        verify: VerifyPromotion,
        known_sites: Sequence[str],
        min_confidence: float,
        recorder: CheckRecorder,
    ) -> None:
        self._preprocessor = preprocessor
        self._codes = codes
        self._links = links
        self._extractor = extractor
        self._verify = verify
        self._known_sites = tuple(known_sites)
        self._min_confidence = min_confidence
        self._recorder = recorder

    async def execute(self, data: bytes) -> CheckReport:
        report = replace(await self._check(data), image_sha256=hashlib.sha256(data).hexdigest())
        await self._recorder.record(report)
        return report

    async def _check(self, data: bytes) -> CheckReport:
        image = await self._preprocessor.prepare(data)  # also rejects non-images early
        ref = await self._find_ref(data)

        try:
            extraction = await self._extractor.extract(image, known_sites=self._known_sites)
        except (ExtractionError, NotAPromotionError):
            if ref is None:
                raise
            logger.warning("extraction failed, using code only site=%s", ref.site_code)
            claim = PromotionClaim(source=ClaimSource.CODE, site_code=ref.site_code)
            return await self._verify.execute(claim, ref=ref)

        claim = extraction.claim
        if ref is not None:
            claim = replace(claim, site_code=ref.site_code)
        report = await self._verify.execute(claim, ref=ref)
        return replace(
            report,
            extraction=extraction,
            needs_review=extraction.confidence < self._min_confidence,
        )

    async def _find_ref(self, data: bytes) -> ProductRef | None:
        for text in await self._codes.read(data):
            ref = self._links.resolve(text)
            if ref is not None:
                return ref
        return None
