"""Wire format of the hisba-main endpoints this service calls (camelCase JSON).

This is the contract proposed to hisba-main; see AGENTS.md -> "Contract with hisba-main".
Unknown fields are ignored so hisba-main can add fields without breaking us.
"""

from datetime import datetime
from decimal import Decimal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from hisba_ai.domain.product import (
    Availability,
    PricePoint,
    ProductCandidate,
    ProductInfo,
    ProductQuery,
)


class _Wire(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")


class ProductDto(_Wire):
    id: str
    site_code: str
    site_name: str | None = None
    name: str
    brand: str | None = None
    model: str | None = None
    category: str | None = None
    url: str | None = None
    image_url: str | None = None

    def to_domain(self) -> ProductInfo:
        return ProductInfo(
            id=self.id,
            site_code=self.site_code,
            site_name=self.site_name,
            name=self.name,
            brand=self.brand,
            model=self.model,
            category=self.category,
            url=self.url,
            image_url=self.image_url,
        )


class SearchRequestDto(_Wire):
    site_code: str | None
    brand: str | None
    model: str | None
    name: str | None
    limit: int

    @classmethod
    def from_query(cls, query: ProductQuery, limit: int) -> "SearchRequestDto":
        return cls(
            site_code=query.site_code,
            brand=query.brand,
            model=query.model,
            name=query.name,
            limit=limit,
        )


class SearchHitDto(_Wire):
    product: ProductDto
    score: float = Field(ge=0, le=1)

    def to_domain(self) -> ProductCandidate:
        return ProductCandidate(product=self.product.to_domain(), score=self.score)


class PricePointDto(_Wire):
    scraped_at: AwareDatetime
    amount: Decimal
    old_amount: Decimal | None = None
    discount_percent: Decimal | None = None
    currency: str
    availability: str = "UNKNOWN"

    def to_domain(self) -> PricePoint:
        try:
            availability = Availability(self.availability.lower())
        except ValueError:
            availability = Availability.UNKNOWN
        return PricePoint(
            at=self.scraped_at,
            amount=self.amount,
            old_amount=self.old_amount,
            discount_percent=self.discount_percent,
            currency=self.currency.upper(),
            availability=availability,
        )


class PriceHistoryDto(_Wire):
    product_id: str
    points: list[PricePointDto]


def iso(value: datetime) -> str:
    """ISO-8601 UTC with ``Z``, the format hisba-main reads as ``Instant``."""
    return value.isoformat().replace("+00:00", "Z")
