"""Turns rule results into one verdict. Kept apart from the rules so the precedence of outcomes
is decided in exactly one place."""

from collections.abc import Sequence

from hisba_ai.domain.claim import PromotionClaim
from hisba_ai.domain.verdict import RuleResult, RuleStatus, Verdict


class VerdictPolicy:
    """Precedence, first match wins:

    1. any rule ``EXEMPT``            -> not regulated (the law does not apply)
    2. no discount advertised         -> no promotion to check
    3. any rule ``FAILED``            -> violation (proven by observed data)
    4. a critical rule inconclusive   -> insufficient data
    5. otherwise                      -> compliant (warnings are reported, not decisive)
    """

    def decide(self, claim: PromotionClaim, results: Sequence[RuleResult]) -> Verdict:
        statuses = {r.status for r in results}
        if RuleStatus.EXEMPT in statuses:
            return Verdict.NOT_REGULATED
        if not claim.advertises_discount:
            return Verdict.NO_PROMOTION
        if RuleStatus.FAILED in statuses:
            return Verdict.VIOLATION
        if any(r.critical and r.status is RuleStatus.INCONCLUSIVE for r in results):
            return Verdict.INSUFFICIENT_DATA
        return Verdict.COMPLIANT
