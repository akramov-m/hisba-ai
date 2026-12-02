"""The core rule: the advertised "before" price must not exceed the lowest price of the
``lookback_days`` (30) days before the promotion started."""

from hisba_ai.domain.money import discount_percent
from hisba_ai.domain.rules.base import Rule, RuleContext
from hisba_ai.domain.verdict import RuleResult, RuleStatus


class LowestPriceRule(Rule):
    code = "lowest_price_30d"
    critical = True

    def evaluate(self, ctx: RuleContext) -> RuleResult:
        a = ctx.analysis
        if a.shown_old_price is None or a.promo_price is None:
            return self._result(RuleStatus.SKIPPED, {"reason": "no_old_price"})
        if a.promotion_start is None:
            # Neither the site nor the label shows when the promotion started, so the 30-day
            # window cannot be placed. Assuming "today" could miss a lower price before the
            # real start, so this is inconclusive, not compliant.
            return self._result(RuleStatus.INCONCLUSIVE, {"reason": "promotion_start_unknown"})
        if a.reference_price is None:
            return self._result(
                RuleStatus.INCONCLUSIVE,
                {"reason": "no_history_before_promotion", "window_start": a.window_start},
            )

        facts = {
            "shown_old_price": a.shown_old_price,
            "reference_price": a.reference_price,
            "reference_at": a.reference_at,
            "promo_price": a.promo_price,
            "currency": ctx.claim.currency,
            "window_start": a.window_start,
            "window_end": a.window_end,
            "start_source": a.start_source.value if a.start_source else None,
            "advertised_discount": discount_percent(a.shown_old_price, a.promo_price),
            "real_discount": discount_percent(a.reference_price, a.promo_price),
        }
        # A lower price seen inside the window proves the violation even if the history has
        # gaps, so this rule does not depend on coverage. Coverage only matters for "passed".
        if a.shown_old_price.compare(a.reference_price) > 0:
            return self._result(RuleStatus.FAILED, facts)
        return self._result(RuleStatus.PASSED, facts)
