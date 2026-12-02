"""Wire format of the hisba-main endpoints this service calls (camelCase JSON).

This is the contract proposed to hisba-main; see AGENTS.md -> "Contract with hisba-main".
Unknown fields are ignored so hisba-main can add fields without breaking us.
"""

from dataclasses import replace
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
from hisba_ai.domain.promotion import (
    DuringPromotion,
    PriceWindowStats,
    Promotion,
    PromotionStatus,
)
from hisba_ai.domain.warning import (
    FakeDiscount,
    FakeDiscountEvidence,
    FakeDiscountType,
    PromotionWarning,
    Sender,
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


class SiteDto(_Wire):
    id: str
    name: str | None = None


class DuringPromotionDto(_Wire):
    observations: int
    min_amount: Decimal | None = None
    max_amount: Decimal | None = None
    min_discount_percent: Decimal | None = None
    max_discount_percent: Decimal | None = None

    def to_domain(self) -> DuringPromotion:
        return DuringPromotion(
            observations=self.observations,
            min_amount=self.min_amount,
            max_amount=self.max_amount,
            min_discount_percent=self.min_discount_percent,
            max_discount_percent=self.max_discount_percent,
        )


class PriceWindowDto(_Wire):
    from_: AwareDatetime = Field(alias="from")
    to: AwareDatetime
    observations: int
    in_stock_observations: int
    min_amount: Decimal | None = None
    max_amount: Decimal | None = None
    average_amount: Decimal | None = None

    def to_domain(self) -> PriceWindowStats:
        return PriceWindowStats(
            start=self.from_,
            end=self.to,
            observations=self.observations,
            in_stock_observations=self.in_stock_observations,
            min_amount=self.min_amount,
            max_amount=self.max_amount,
            average_amount=self.average_amount,
        )


class PromotionDetailsDto(_Wire):
    """``GET /api/promotions/{promotionId}``. ``id`` is the row that started the promotion."""

    id: str
    status: str
    product: ProductDto
    site: SiteDto | None = None
    started_at: AwareDatetime
    ended_at: AwareDatetime | None = None
    first_price: PricePointDto
    last_price: PricePointDto
    during_promotion: DuringPromotionDto
    last_price_before_promotion: PricePointDto | None = None
    before30_days: PriceWindowDto = Field(alias="before30Days")
    before120_days: PriceWindowDto = Field(alias="before120Days")
    history: list[PricePointDto] = Field(default_factory=list)

    def to_domain(self) -> Promotion:
        product = self.product.to_domain()
        if product.site_name is None and self.site is not None:
            product = replace(product, site_name=self.site.name)
        status = PromotionStatus.ENDED if self.status.upper() == "ENDED" else PromotionStatus.ACTIVE
        before = self.last_price_before_promotion
        return Promotion(
            id=self.id,
            status=status,
            product=product,
            started_at=self.started_at,
            ended_at=self.ended_at,
            first_price=self.first_price.to_domain(),
            last_price=self.last_price.to_domain(),
            during=self.during_promotion.to_domain(),
            last_price_before=before.to_domain() if before else None,
            before_30_days=self.before30_days.to_domain(),
            before_120_days=self.before120_days.to_domain(),
            history=tuple(p.to_domain() for p in self.history),
        )


class UserDto(_Wire):
    id: str | None = None
    email: str | None = None
    full_name: str | None = None
    role: str | None = None

    def to_domain(self) -> Sender:
        return Sender(full_name=self.full_name, email=self.email, role=self.role)


class EvidenceDto(_Wire):
    promotion_id: str
    promotion_started_at: AwareDatetime
    promotion_amount: Decimal
    claimed_old_amount: Decimal | None = None
    claimed_discount_percent: Decimal | None = None
    real_discount_percent: Decimal | None = None
    lowest_price_before: Decimal | None = None
    highest_price_before: Decimal | None = None
    price_before_raise: Decimal | None = None
    raised_price: Decimal | None = None
    raise_percent: Decimal | None = None
    raised_at: AwareDatetime | None = None
    observations_before: int = 0
    currency: str

    def to_domain(self) -> FakeDiscountEvidence:
        return FakeDiscountEvidence(
            promotion_id=self.promotion_id,
            promotion_started_at=self.promotion_started_at,
            promotion_amount=self.promotion_amount,
            currency=self.currency.upper(),
            observations_before=self.observations_before,
            claimed_old_amount=self.claimed_old_amount,
            claimed_discount_percent=self.claimed_discount_percent,
            real_discount_percent=self.real_discount_percent,
            lowest_price_before=self.lowest_price_before,
            highest_price_before=self.highest_price_before,
            price_before_raise=self.price_before_raise,
            raised_price=self.raised_price,
            raise_percent=self.raise_percent,
            raised_at=self.raised_at,
        )


class ReviewDto(_Wire):
    note: str | None = None


class FakeDiscountDto(_Wire):
    id: str
    status: str
    types: list[str] = Field(default_factory=list)
    evidence: EvidenceDto
    detections_count: int = 1
    detected_at: AwareDatetime | None = None
    last_detected_at: AwareDatetime | None = None
    review: ReviewDto | None = None

    def to_domain(self) -> FakeDiscount:
        known = {t.name: t for t in FakeDiscountType}
        return FakeDiscount(
            id=self.id,
            status=self.status,
            # A type added later by hisba-main is ignored rather than failing the message.
            types=tuple(known[t.upper()] for t in self.types if t.upper() in known),
            evidence=self.evidence.to_domain(),
            detections_count=self.detections_count,
            detected_at=self.detected_at,
            last_detected_at=self.last_detected_at,
            review_note=self.review.note if self.review else None,
        )


class WarningPromotionMessageDto(_Wire):
    """A ``warning-promotion`` Kafka record (hisba-main ``WarningPromotionMessage``)."""

    schema_version: int
    message_id: str
    sent_at: AwareDatetime
    sent_by: UserDto | None = None
    fake_discount: FakeDiscountDto
    promotion: PromotionDetailsDto

    def to_domain(self) -> PromotionWarning:
        return PromotionWarning(
            message_id=self.message_id,
            sent_at=self.sent_at,
            sent_by=self.sent_by.to_domain() if self.sent_by else None,
            fake_discount=self.fake_discount.to_domain(),
            promotion=self.promotion.to_domain(),
        )


def iso(value: datetime) -> str:
    """ISO-8601 UTC with ``Z``, the format hisba-main reads as ``Instant``."""
    return value.isoformat().replace("+00:00", "Z")
