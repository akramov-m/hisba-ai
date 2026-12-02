"""Does the site currently sell at the promotional price the user saw?"""

from dataclasses import dataclass
from datetime import timedelta

from hisba_ai.domain.claim import ClaimSource
from hisba_ai.domain.rules.base import Rule, RuleContext
from hisba_ai.domain.verdict import Fact, RuleResult, RuleStatus


@dataclass(frozen=True, slots=True)
class CurrentPriceSettings:
    max_staleness_days: int = 3  # older observations do not tell what the site sells today


class CurrentPriceRule(Rule):
    """A mismatch is only a warning: offline stores may legally price differently from the site,
    and the promotion may have started after the last crawl."""

    code = "current_price_matches"

    def __init__(self, settings: CurrentPriceSettings) -> None:
        self._settings = settings

    def evaluate(self, ctx: RuleContext) -> RuleResult:
        claim, a = ctx.claim, ctx.analysis
        if claim.source is ClaimSource.CODE or claim.new_price is None:
            return self._result(RuleStatus.SKIPPED, {"reason": "prices_from_site"})
        latest = a.latest
        if latest is None:
            return self._result(RuleStatus.INCONCLUSIVE, {"reason": "no_observations"})

        facts: dict[str, Fact] = {
            "claimed_price": claim.new_price,
            "site_price": latest.amount,
            "observed_at": latest.at,
            "currency": claim.currency,
        }
        if a.checked_at - latest.at > timedelta(days=self._settings.max_staleness_days):
            return self._result(RuleStatus.INCONCLUSIVE, {**facts, "reason": "stale"})
        if latest.amount.compare(claim.new_price) == 0:
            return self._result(RuleStatus.PASSED, facts)
        return self._result(RuleStatus.WARNING, facts)
