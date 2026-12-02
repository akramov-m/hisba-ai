"""Derives the facts every rule needs from the claim and the price history, once.

Rules only read a ``PromotionAnalysis``; none of them walks the history on its own. This keeps
each rule a few lines long and guarantees they all agree on, for example, when the promotion
started.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from hisba_ai.domain.claim import PromotionClaim
from hisba_ai.domain.product import PriceHistory, PricePoint


@dataclass(frozen=True, slots=True)
class AnalysisSettings:
    lookback_days: int = 30  # the law: lowest price of the 30 days before the promotion


@dataclass(frozen=True, slots=True)
class PromotionAnalysis:
    checked_at: datetime
    promo_price: Decimal | None  # price the buyer pays during the promotion
    shown_old_price: Decimal | None  # the "before" price the shop shows
    latest: PricePoint | None  # newest observation of the site
    promotion_start: datetime | None  # first observation of the current promo-price run
    promotion_start_observed: bool  # False when the start is unknown and ``checked_at`` is used
    window_start: datetime | None
    window_end: datetime | None
    window_points: tuple[PricePoint, ...]  # offered observations in [window_start, window_end)
    reference_price: Decimal | None  # lowest price in the window: the legal "before" price
    reference_at: datetime | None  # when that lowest price was observed


class PromotionAnalyzer:
    def __init__(self, settings: AnalysisSettings) -> None:
        self._settings = settings

    def analyze(
        self,
        claim: PromotionClaim,
        history: PriceHistory,
        checked_at: datetime,
        *,
        known_start: datetime | None = None,
    ) -> PromotionAnalysis:
        """``known_start``: the promotion start when it is already known (hisba-main detects
        promotions itself, including ended ones, where the trailing-run search cannot work)."""
        points = tuple(p for p in history.points if p.currency == claim.currency and p.offered)
        promo_price = claim.new_price
        start = known_start or self._promotion_start(points, promo_price)
        observed = start is not None
        anchor = start if start is not None else checked_at

        window_start = anchor - timedelta(days=self._settings.lookback_days)
        window = tuple(p for p in points if window_start <= p.at < anchor)
        lowest = min(window, key=lambda p: (p.amount, p.at), default=None)

        return PromotionAnalysis(
            checked_at=checked_at,
            promo_price=promo_price,
            shown_old_price=claim.old_price,
            latest=history.latest,
            promotion_start=anchor,
            promotion_start_observed=observed,
            window_start=window_start,
            window_end=anchor,
            window_points=window,
            reference_price=lowest.amount if lowest else None,
            reference_at=lowest.at if lowest else None,
        )

    @staticmethod
    def _promotion_start(
        points: tuple[PricePoint, ...], promo_price: Decimal | None
    ) -> datetime | None:
        """Start of the trailing run of observations at the promotional price.

        Walks back from the newest observation while the site still showed the promo price. If
        the newest observation is not at that price, the site does not run this promotion
        (or no longer does) and the start is unknown.
        """
        if promo_price is None:
            return None
        start: datetime | None = None
        for point in reversed(points):
            if point.amount.compare(promo_price) != 0:
                break
            start = point.at
        return start
