"""Core use case: claim -> product -> price history -> rules -> verdict -> report.

Every entry point (photo, scanned code, manual) ends here, so the legal check is implemented
once.
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from hisba_ai.application.product_resolver import ProductResolver, Resolution
from hisba_ai.application.report import CheckReport, ReportWriter, RuleOutcome
from hisba_ai.application.rule_engine import RuleEngine
from hisba_ai.domain.analysis import PromotionAnalyzer
from hisba_ai.domain.claim import PromotionClaim
from hisba_ai.domain.policy import VerdictPolicy
from hisba_ai.domain.ports import Clock, PriceHistorySource
from hisba_ai.domain.product import PriceHistory, ProductRef
from hisba_ai.domain.rules import RuleContext
from hisba_ai.domain.verdict import Verdict

logger = logging.getLogger(__name__)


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
        analyzer: PromotionAnalyzer,
        engine: RuleEngine,
        policy: VerdictPolicy,
        writer: ReportWriter,
        clock: Clock,
        settings: VerifySettings,
        new_id: Callable[[], str] = lambda: str(uuid.uuid4()),
    ) -> None:
        self._resolver = resolver
        self._history = history
        self._analyzer = analyzer
        self._engine = engine
        self._policy = policy
        self._writer = writer
        self._clock = clock
        self._settings = settings
        self._new_id = new_id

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
            return self._unresolved(claim, resolution, now)

        points = await self._history.history(
            product.id, since=now - timedelta(days=self._settings.history_days), until=now
        )
        history = PriceHistory(product_id=product.id, points=tuple(points))
        if not claim.has_prices and history.latest is not None:
            claim = claim.with_listing_prices(history.latest)

        analysis = self._analyzer.analyze(claim, history, now)
        results = self._engine.evaluate(
            RuleContext(claim=claim, product=product, history=history, analysis=analysis)
        )
        verdict = self._policy.decide(claim, results)
        logger.info(
            "check done product=%s site=%s verdict=%s source=%s",
            product.id,
            product.site_code,
            verdict,
            claim.source,
        )
        return CheckReport(
            id=self._new_id(),
            checked_at=now,
            verdict=verdict,
            title=self._writer.title(verdict),
            summary=self._writer.summary(verdict, results, product),
            claim=claim,
            product=product,
            candidates=resolution.candidates,
            analysis=analysis,
            rules=tuple(RuleOutcome(r, self._writer.rule_message(r)) for r in results),
            history=history.points,
        )

    def _unresolved(
        self, claim: PromotionClaim, resolution: Resolution, now: datetime
    ) -> CheckReport:
        verdict = Verdict.AMBIGUOUS_PRODUCT if resolution.candidates else Verdict.PRODUCT_NOT_FOUND
        return CheckReport(
            id=self._new_id(),
            checked_at=now,
            verdict=verdict,
            title=self._writer.title(verdict),
            summary=self._writer.summary(verdict, (), None),
            claim=claim,
            candidates=resolution.candidates,
        )
