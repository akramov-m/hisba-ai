"""What the shop claims: the promotion as the user saw it on a label, banner or product page."""

from dataclasses import dataclass, replace
from decimal import Decimal
from enum import StrEnum

from hisba_ai.domain.product import PricePoint, ProductQuery


class ClaimSource(StrEnum):
    PHOTO = "photo"  # read from a photo by the vision model
    CODE = "code"  # QR on a shelf label: prices come from the site itself
    MANUAL = "manual"  # sent explicitly by the client (e.g. after choosing a candidate)
    PROMOTION = "promotion"  # a promotion hisba-main detected: prices come from the site itself


@dataclass(frozen=True, slots=True)
class PromotionClaim:
    source: ClaimSource
    site_code: str | None = None
    store_name: str | None = None
    brand: str | None = None
    model: str | None = None
    product_name: str | None = None
    category: str | None = None
    old_price: Decimal | None = None  # the crossed-out "before" price
    new_price: Decimal | None = None  # the promotional price
    discount_percent: Decimal | None = None  # the advertised percent
    currency: str = "UZS"

    @property
    def has_prices(self) -> bool:
        return self.new_price is not None

    @property
    def advertises_discount(self) -> bool:
        return self.old_price is not None or self.discount_percent is not None

    @property
    def prices_from_site(self) -> bool:
        """The prices are the site's own, so comparing them with the site is pointless."""
        return self.source in (ClaimSource.CODE, ClaimSource.PROMOTION)

    def query(self) -> ProductQuery:
        return ProductQuery(
            site_code=self.site_code,
            brand=self.brand,
            model=self.model,
            name=self.product_name,
        )

    def with_listing_prices(self, point: PricePoint) -> "PromotionClaim":
        """Fills missing prices from what the site shows now (the QR flow has no photo)."""
        return replace(
            self,
            new_price=self.new_price if self.new_price is not None else point.amount,
            old_price=self.old_price if self.old_price is not None else point.old_amount,
            discount_percent=(
                self.discount_percent
                if self.discount_percent is not None
                else point.discount_percent
            ),
            currency=point.currency,
        )
