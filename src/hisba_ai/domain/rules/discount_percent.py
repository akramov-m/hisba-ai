"""Does the advertised percent match the two advertised prices?"""

from dataclasses import dataclass
from decimal import Decimal

from hisba_ai.domain.money import discount_percent
from hisba_ai.domain.rules.base import Rule, RuleContext
from hisba_ai.domain.verdict import RuleResult, RuleStatus


@dataclass(frozen=True, slots=True)
class PercentSettings:
    # Shops round "39.6%" to "40%"; a full percentage point absorbs that rounding.
    tolerance: Decimal = Decimal("1")


class DiscountPercentRule(Rule):
    code = "discount_percent_matches"

    def __init__(self, settings: PercentSettings) -> None:
        self._settings = settings

    def evaluate(self, ctx: RuleContext) -> RuleResult:
        claim = ctx.claim
        old, new, advertised = claim.old_price, claim.new_price, claim.discount_percent
        if old is None or new is None or advertised is None:
            return self._result(RuleStatus.SKIPPED, {"reason": "incomplete_claim"})

        actual = discount_percent(old, new)
        facts = {"advertised_percent": advertised, "computed_percent": actual}
        if abs(actual - advertised) <= self._settings.tolerance:
            return self._result(RuleStatus.PASSED, facts)
        return self._result(RuleStatus.FAILED, facts)
