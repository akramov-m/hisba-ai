"""A promotion as hisba-main detects it: a run of consecutive on-sale observations of one product.

hisba-main returns facts only (prices before, during and after the run); judging the promotion
is this service's job.
"""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from hisba_ai.domain.claim import ClaimSource, PromotionClaim
from hisba_ai.domain.product import PricePoint, ProductInfo


class PromotionStatus(StrEnum):
    ACTIVE = "active"
    ENDED = "ended"


@dataclass(frozen=True, slots=True)
class PriceWindowStats:
    """Prices in ``[start, end)`` before the promotion; min/max/average ignore out-of-stock."""

    start: datetime
    end: datetime
    observations: int
    in_stock_observations: int
    min_amount: Decimal | None = None
    max_amount: Decimal | None = None
    average_amount: Decimal | None = None


@dataclass(frozen=True, slots=True)
class DuringPromotion:
    observations: int
    min_amount: Decimal | None = None
    max_amount: Decimal | None = None
    min_discount_percent: Decimal | None = None
    max_discount_percent: Decimal | None = None


@dataclass(frozen=True, slots=True)
class Promotion:
    id: str
    status: PromotionStatus
    product: ProductInfo
    started_at: datetime
    first_price: PricePoint  # the observation that started the promotion
    last_price: PricePoint  # the newest observation inside the promotion
    during: DuringPromotion
    before_30_days: PriceWindowStats
    before_120_days: PriceWindowStats
    ended_at: datetime | None = None
    last_price_before: PricePoint | None = None
    history: tuple[PricePoint, ...] = field(default_factory=tuple)

    def claim(self) -> PromotionClaim:
        """What the site advertised when the promotion started.

        The law compares the "before" price shown **at the start** of a promotion with the
        lowest price of the 30 days before it, so the first observation is the claim.
        """
        p, start = self.product, self.first_price
        return PromotionClaim(
            source=ClaimSource.PROMOTION,
            site_code=p.site_code,
            store_name=p.site_name,
            brand=p.brand,
            model=p.model,
            product_name=p.name,
            category=p.category,
            old_price=start.old_amount,
            new_price=start.amount,
            discount_percent=start.discount_percent,
            currency=start.currency,
        )
