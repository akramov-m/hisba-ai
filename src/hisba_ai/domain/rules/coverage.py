"""Is the price history good enough to say "no lower price existed" with confidence?"""

from dataclasses import dataclass
from datetime import timedelta

from hisba_ai.domain.rules.base import Rule, RuleContext
from hisba_ai.domain.verdict import RuleResult, RuleStatus


@dataclass(frozen=True, slots=True)
class CoverageSettings:
    lookback_days: int = 30
    min_ratio: float = 0.8  # share of the window's days with at least one observation
    grace_days: int = 1  # first observation may be this late (the crawler runs once a day)


class HistoryCoverageRule(Rule):
    code = "history_coverage"
    critical = True

    def __init__(self, settings: CoverageSettings) -> None:
        self._settings = settings

    def evaluate(self, ctx: RuleContext) -> RuleResult:
        a = ctx.analysis
        if not ctx.claim.advertises_discount:
            return self._result(RuleStatus.SKIPPED, {"reason": "no_promotion"})
        if a.window_start is None:
            return self._result(RuleStatus.INCONCLUSIVE, {"reason": "promotion_start_unknown"})

        days = {p.at.date() for p in a.window_points}
        ratio = len(days) / self._settings.lookback_days
        first = ctx.history.first
        starts_in_time = first is not None and first.at <= a.window_start + timedelta(
            days=self._settings.grace_days
        )
        facts = {
            "observed_days": len(days),
            "lookback_days": self._settings.lookback_days,
            "first_observation": first.at if first else None,
            "window_start": a.window_start,
        }
        if starts_in_time and ratio >= self._settings.min_ratio:
            return self._result(RuleStatus.PASSED, facts)
        return self._result(RuleStatus.INCONCLUSIVE, facts)
