"""The result of a check and the port that words it for people."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from hisba_ai.domain.analysis import PromotionAnalysis
from hisba_ai.domain.claim import PromotionClaim
from hisba_ai.domain.ports import Extraction
from hisba_ai.domain.product import PricePoint, ProductCandidate, ProductInfo
from hisba_ai.domain.verdict import Fact, RuleResult, Verdict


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


class ReportWriter(Protocol):
    """Words a verdict for the end user. Swappable per language (uz, ru, en)."""

    def title(self, verdict: Verdict) -> str: ...

    def summary(
        self, verdict: Verdict, results: Sequence[RuleResult], product: ProductInfo | None
    ) -> str: ...

    def rule_message(self, result: RuleResult) -> str: ...

    # Formatting, so every user-facing number (reports and AI answers) looks the same.
    def money(self, value: Fact) -> str: ...

    def pct(self, value: Fact) -> str: ...

    def date(self, value: Fact) -> str: ...
