"""Use case for flows that start from a claim: claim -> product -> price history -> evaluation.

Photo, scanned code and manual checks end here; the judgement itself is ``PromotionEvaluator``.
"""

from dataclasses import dataclass
from datetime import timedelta

from hisba_ai.application.evaluator import PromotionEvaluator
from hisba_ai.application.product_resolver import ProductResolver
from hisba_ai.application.report import CheckReport
from hisba_ai.domain.claim import PromotionClaim
from hisba_ai.domain.ports import Clock, PriceHistorySource
from hisba_ai.domain.product import PriceHistory, ProductRef


@dataclass(frozen=True, slots=True)
class VerifySettings:
    # How far back to load history. Must cover a long-running promotion plus the 30-day window
    # before it; a promotion older than this makes the result "insufficient data", not wrong.
    history_days: int = 120


class VerifyPromotion:
    def __init__(
        self,
        *,
        resolver: ProductResolver,
        history: PriceHistorySource,
        evaluator: PromotionEvaluator,
        clock: Clock,
        settings: VerifySettings,
    ) -> None:
        self._resolver = resolver
        self._history = history
        self._evaluator = evaluator
        self._clock = clock
        self._settings = settings

    async def execute(
        self,
        claim: PromotionClaim,
        *,
        ref: ProductRef | None = None,
        product_id: str | None = None,
    ) -> CheckReport:
        now = self._clock()
        resolution = await self._resolver.resolve(claim, ref=ref, product_id=product_id)
        product = resolution.product
        if product is None:
            return self._evaluator.unresolved(claim, now, resolution.candidates)

        points = await self._history.history(
            product.id, since=now - timedelta(days=self._settings.history_days), until=now
        )
        history = PriceHistory(product_id=product.id, points=tuple(points))
        if not claim.has_prices and history.latest is not None:
            claim = claim.with_listing_prices(history.latest)
        return self._evaluator.evaluate(
            claim, product, history, now, candidates=resolution.candidates
        )
