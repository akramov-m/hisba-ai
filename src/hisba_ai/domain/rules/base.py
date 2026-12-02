"""Rule contract. A rule is a pure function of a ``RuleContext``: no I/O, no clock, no text."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import ClassVar

from hisba_ai.domain.analysis import PromotionAnalysis
from hisba_ai.domain.claim import PromotionClaim
from hisba_ai.domain.product import PriceHistory, ProductInfo
from hisba_ai.domain.verdict import Fact, RuleResult, RuleStatus


@dataclass(frozen=True, slots=True)
class RuleContext:
    claim: PromotionClaim
    product: ProductInfo
    history: PriceHistory
    analysis: PromotionAnalysis


class Rule(ABC):
    """Base class for every check.

    ``code`` is a stable identifier (API clients and report templates key on it). ``critical``
    rules decide the verdict when they cannot be evaluated: if a critical rule is inconclusive,
    the verdict is "insufficient data" rather than "compliant".
    """

    code: ClassVar[str]
    critical: ClassVar[bool] = False

    @abstractmethod
    def evaluate(self, ctx: RuleContext) -> RuleResult: ...

    def _result(self, status: RuleStatus, facts: Mapping[str, Fact] | None = None) -> RuleResult:
        return RuleResult(
            code=self.code, status=status, critical=self.critical, facts=dict(facts or {})
        )
