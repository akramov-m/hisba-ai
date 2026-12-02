"""The legal check itself: analysis -> rules -> verdict -> worded report.

Shared by every flow that already knows the product and its history (photo, QR, manual, a
promotion from hisba-main), so a promotion is judged the same way whatever the entry point.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import datetime

from hisba_ai.application.report import CheckReport, ReportWriter, RuleOutcome
from hisba_ai.application.rule_engine import RuleEngine
from hisba_ai.domain.analysis import PromotionAnalyzer
from hisba_ai.domain.claim import PromotionClaim
from hisba_ai.domain.policy import VerdictPolicy
from hisba_ai.domain.product import PriceHistory, ProductCandidate, ProductInfo
from hisba_ai.domain.rules import RuleContext
from hisba_ai.domain.verdict import Verdict

logger = logging.getLogger(__name__)


class PromotionEvaluator:
    def __init__(
        self,
        *,
        analyzer: PromotionAnalyzer,
        engine: RuleEngine,
        policy: VerdictPolicy,
        writer: ReportWriter,
        new_id: Callable[[], str] = lambda: str(uuid.uuid4()),
    ) -> None:
        self._analyzer = analyzer
        self._engine = engine
        self._policy = policy
        self._writer = writer
        self._new_id = new_id

    def evaluate(
        self,
        claim: PromotionClaim,
        product: ProductInfo,
        history: PriceHistory,
        checked_at: datetime,
        *,
        candidates: tuple[ProductCandidate, ...] = (),
        known_start: datetime | None = None,
    ) -> CheckReport:
        analysis = self._analyzer.analyze(claim, history, checked_at, known_start=known_start)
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
            checked_at=checked_at,
            verdict=verdict,
            title=self._writer.title(verdict),
            summary=self._writer.summary(verdict, results, product),
            claim=claim,
            product=product,
            candidates=candidates,
            analysis=analysis,
            rules=tuple(RuleOutcome(r, self._writer.rule_message(r)) for r in results),
            history=history.points,
        )

    def unresolved(
        self,
        claim: PromotionClaim,
        checked_at: datetime,
        candidates: tuple[ProductCandidate, ...],
    ) -> CheckReport:
        """Report for a claim whose product could not be pinned down (no rules run)."""
        verdict = Verdict.AMBIGUOUS_PRODUCT if candidates else Verdict.PRODUCT_NOT_FOUND
        return CheckReport(
            id=self._new_id(),
            checked_at=checked_at,
            verdict=verdict,
            title=self._writer.title(verdict),
            summary=self._writer.summary(verdict, (), None),
            claim=claim,
            candidates=candidates,
        )
