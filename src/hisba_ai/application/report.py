"""The result of a check and the port that words it for people."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from hisba_ai.domain.analysis import PromotionAnalysis
from hisba_ai.domain.claim import PromotionClaim
from hisba_ai.domain.ports import Extraction
from hisba_ai.domain.product import PricePoint, ProductCandidate, ProductInfo
from hisba_ai.domain.verdict import RuleResult, Verdict


@dataclass(frozen=True, slots=True)
class RuleOutcome:
    result: RuleResult
    message: str


@dataclass(frozen=True, slots=True)
class CheckReport:
    id: str
    checked_at: datetime
    verdict: Verdict
    title: str
    summary: str
    claim: PromotionClaim
    product: ProductInfo | None = None
    candidates: tuple[ProductCandidate, ...] = ()
    analysis: PromotionAnalysis | None = None
    rules: tuple[RuleOutcome, ...] = ()
    history: tuple[PricePoint, ...] = ()
    extraction: Extraction | None = field(default=None)
    # The numbers were read from a photo with low confidence: the client should show them to
    # the user for confirmation (and resend through the manual check if corrected).
    needs_review: bool = False
    # SHA-256 of the uploaded photo (hex), so saved results can be matched to the image without
    # storing it. ``None`` for QR and manual checks.
    image_sha256: str | None = None


class ReportWriter(Protocol):
    """Words a verdict for the end user. Swappable per language (uz, ru, en)."""

    def title(self, verdict: Verdict) -> str: ...

    def summary(
        self, verdict: Verdict, results: Sequence[RuleResult], product: ProductInfo | None
    ) -> str: ...

    def rule_message(self, result: RuleResult) -> str: ...
