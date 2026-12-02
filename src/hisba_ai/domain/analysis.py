"""Derives the facts every rule needs from the claim and the price history, once.

Rules only read a ``PromotionAnalysis``; none of them walks the history on its own. This keeps
each rule a few lines long and guarantees they all agree on, for example, when the promotion
started.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, tzinfo
from decimal import Decimal
from enum import StrEnum

from hisba_ai.domain.claim import PromotionClaim
from hisba_ai.domain.product import PriceHistory, PricePoint


@dataclass(frozen=True, slots=True)
class AnalysisSettings:
    lookback_days: int = 30  # the law: lowest price of the 30 days before the promotion
    # Zone of the dates printed on labels ("Aksiya 01.12 dan"): a printed date starts at local
    # midnight. Asia/Tashkent in production (``display_timezone``).
    local_tz: tzinfo = UTC


class StartSource(StrEnum):
    SITE = "site"  # first crawl that showed the promo price (trailing run)
    LABEL = "label"  # start date printed on the label / banner


@dataclass(frozen=True, slots=True)
class PromotionAnalysis:
    checked_at: datetime
    promo_price: Decimal | None  # price the buyer pays during the promotion
    shown_old_price: Decimal | None  # the "before" price the shop shows
    latest: PricePoint | None  # newest observation of the site
    # When the promotion started; ``None`` when neither the site nor the label shows it. Then
    # the 30-day window cannot be placed and the legal check is "insufficient data": dating the
    # promotion "today" could hide a lower price from before the real start.
    promotion_start: datetime | None
    start_source: StartSource | None
    window_start: datetime | None
    window_end: datetime | None
    window_points: tuple[PricePoint, ...]  # offered observations in [window_start, window_end)
    reference_price: Decimal | None  # lowest price in the window: the legal "before" price
    reference_at: datetime | None  # when that lowest price was observed


class PromotionAnalyzer:
    def __init__(self, settings: AnalysisSettings) -> None:
        self._settings = settings

    def analyze(
        self, claim: PromotionClaim, history: PriceHistory, checked_at: datetime
    ) -> PromotionAnalysis:
        points = tuple(p for p in history.points if p.currency == claim.currency and p.offered)
        promo_price = claim.new_price
        start, source = self._start(claim, points)
        if start is None:
            return PromotionAnalysis(
                checked_at=checked_at,
                promo_price=promo_price,
                shown_old_price=claim.old_price,
                latest=history.latest,
                promotion_start=None,
                start_source=None,
                window_start=None,
                window_end=None,
                window_points=(),
                reference_price=None,
                reference_at=None,
            )

        window_start = start - timedelta(days=self._settings.lookback_days)
        window = tuple(p for p in points if window_start <= p.at < start)
        lowest = min(window, key=lambda p: (p.amount, p.at), default=None)

        return PromotionAnalysis(
            checked_at=checked_at,
            promo_price=promo_price,
            shown_old_price=claim.old_price,
            latest=history.latest,
            promotion_start=start,
            start_source=source,
            window_start=window_start,
            window_end=start,
            window_points=window,
            reference_price=lowest.amount if lowest else None,
            reference_at=lowest.at if lowest else None,
        )

    def _start(
        self, claim: PromotionClaim, points: tuple[PricePoint, ...]
    ) -> tuple[datetime | None, StartSource | None]:
        """The earlier of the site-observed start and the date printed on the label.

        Earlier wins: if the site already sold at the promo price before the printed date, the
        promotion had started there, and the 30 days before that are the ones that count.
        """
        candidates: list[tuple[datetime, StartSource]] = []
        observed = self._promotion_start(points, claim.new_price)
        if observed is not None:
            candidates.append((observed, StartSource.SITE))
        if claim.promotion_start_date is not None:
            local_midnight = datetime.combine(
                claim.promotion_start_date, time(), tzinfo=self._settings.local_tz
            )
            candidates.append((local_midnight.astimezone(UTC), StartSource.LABEL))
        if not candidates:
            return None, None
        return min(candidates, key=lambda c: c[0])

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
