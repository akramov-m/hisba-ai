"""Products and their price history, as hisba-main reports them."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum


class Availability(StrEnum):
    IN_STOCK = "in_stock"
    OUT_OF_STOCK = "out_of_stock"
    PRE_ORDER = "pre_order"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ProductInfo:
    """One offer on one site (hisba-main ``products`` row)."""

    id: str
    site_code: str
    name: str
    site_name: str | None = None
    brand: str | None = None
    model: str | None = None
    category: str | None = None
    url: str | None = None
    image_url: str | None = None


@dataclass(frozen=True, slots=True)
class PricePoint:
    """One crawler observation (hisba-main ``products_price_history`` row)."""

    at: datetime
    amount: Decimal
    currency: str
    old_amount: Decimal | None = None
    discount_percent: Decimal | None = None
    availability: Availability = Availability.UNKNOWN

    def __post_init__(self) -> None:
        if self.at.tzinfo is None:
            raise ValueError("PricePoint.at must be timezone-aware (UTC instant)")

    @property
    def offered(self) -> bool:
        """Whether a buyer could actually pay this price at that moment."""
        return self.availability is not Availability.OUT_OF_STOCK


@dataclass(frozen=True, slots=True)
class PriceHistory:
    """Observations of one product, oldest first."""

    product_id: str
    points: tuple[PricePoint, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        ordered = tuple(sorted(self.points, key=lambda p: p.at))
        object.__setattr__(self, "points", ordered)

    @property
    def latest(self) -> PricePoint | None:
        return self.points[-1] if self.points else None

    @property
    def first(self) -> PricePoint | None:
        return self.points[0] if self.points else None


@dataclass(frozen=True, slots=True)
class ProductRef:
    """Exact pointer to a product, e.g. from a QR code on a shelf label."""

    site_code: str
    url: str | None = None
    external_id: str | None = None


@dataclass(frozen=True, slots=True)
class ProductQuery:
    """Fuzzy description of a product, e.g. read from a photo."""

    site_code: str | None = None
    brand: str | None = None
    model: str | None = None
    name: str | None = None

    @property
    def is_empty(self) -> bool:
        return not (self.brand or self.model or self.name)


@dataclass(frozen=True, slots=True)
class ProductCandidate:
    """A search hit with hisba-main's match score in ``[0, 1]``."""

    product: ProductInfo
    score: float
