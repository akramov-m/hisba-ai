"""Public API contract (camelCase JSON). Domain objects are never returned directly.

Field descriptions here are what the frontend sees in Swagger and in generated TypeScript types,
so they are written for the frontend developer.
"""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer
from pydantic.alias_generators import to_camel

from hisba_ai.application.explain_promotion import AnswerSource, PromotionExplanation
from hisba_ai.application.report import CheckReport
from hisba_ai.domain.analysis import PromotionAnalysis
from hisba_ai.domain.claim import ClaimSource, PromotionClaim
from hisba_ai.domain.money import discount_percent
from hisba_ai.domain.product import PricePoint, ProductCandidate, ProductInfo
from hisba_ai.domain.promotion import PriceWindowStats, Promotion, PromotionStatus
from hisba_ai.domain.verdict import RuleStatus, Verdict

# Money goes out as a decimal string ("4999000.00"), like the crawler's Kafka contract, so no
# client ever parses it through a float.
Money = Annotated[
    Decimal,
    PlainSerializer(lambda v: format(v, "f"), return_type=str),
    Field(description='Decimal string, e.g. `"3000000"`. Never parse through a float.'),
]


class _Out(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class ClaimOut(_Out):
    """What the shop advertises, as read from the photo / QR / request."""

    source: ClaimSource = Field(
        description="`photo`: read by AI · `code`: QR, prices from the site · `manual`: sent by "
        "the client · `promotion`: a promotion detected by hisba-main, prices from the site"
    )
    site_code: str | None = Field(description="Marketplace code (`idea`, `alifshop`, ...)")
    store_name: str | None = Field(description="Store name as printed on the label")
    brand: str | None
    model: str | None = Field(description="Manufacturer model code, e.g. `WW70T4020EE`")
    product_name: str | None
    category: str | None
    old_price: Money | None = Field(description='Crossed-out "before" price')
    new_price: Money | None = Field(description="Promotional price the buyer pays")
    discount_percent: Money | None = Field(description='Advertised discount, e.g. `"40"`')
    currency: str = Field(description="ISO 4217, normally `UZS`")

    @classmethod
    def of(cls, c: PromotionClaim) -> "ClaimOut":
        return cls(
            source=c.source,
            site_code=c.site_code,
            store_name=c.store_name,
            brand=c.brand,
            model=c.model,
            product_name=c.product_name,
            category=c.category,
            old_price=c.old_price,
            new_price=c.new_price,
            discount_percent=c.discount_percent,
            currency=c.currency,
        )


class ProductOut(_Out):
    """A product offer in hisba-main (one site)."""

    id: str = Field(description="hisba-main product id; send it as `productId` to /manual")
    site_code: str
    site_name: str | None
    name: str
    brand: str | None
    model: str | None
    category: str | None
    url: str | None = Field(description="Product page on the marketplace")
    image_url: str | None

    @classmethod
    def of(cls, p: ProductInfo) -> "ProductOut":
        return cls(
            id=p.id,
            site_code=p.site_code,
            site_name=p.site_name,
            name=p.name,
            brand=p.brand,
            model=p.model,
            category=p.category,
            url=p.url,
            image_url=p.image_url,
        )


class CandidateOut(_Out):
    product: ProductOut
    score: float = Field(ge=0, le=1, description="Match quality, 1 = exact model match")

    @classmethod
    def of(cls, c: ProductCandidate) -> "CandidateOut":
        return cls(product=ProductOut.of(c.product), score=c.score)


class AnalysisOut(_Out):
    """The numbers behind the verdict. Show these next to the price-history chart."""

    promo_price: Money | None = Field(description="Price during the promotion")
    shown_old_price: Money | None = Field(description='"Before" price the shop shows')
    reference_price: Money | None = Field(
        description='Lowest price in the 30 days before the promotion: the legal "before" '
        "price. `null` when there is no history before the promotion."
    )
    reference_at: datetime | None = Field(description="When the reference price was observed")
    promotion_start: datetime | None = Field(description="First day at the promotional price")
    promotion_start_observed: bool = Field(
        description="`false`: the site never showed the promo price, the check time was used"
    )
    window_start: datetime | None = Field(description="Start of the 30-day window")
    window_end: datetime | None = Field(description="End of the 30-day window (= promotion start)")
    advertised_discount_percent: Money | None = Field(
        description="Discount computed from the shown prices"
    )
    real_discount_percent: Money | None = Field(
        description="Discount relative to the reference price: what the buyer really saves"
    )

    @classmethod
    def of(cls, a: PromotionAnalysis) -> "AnalysisOut":
        def pct(old: Decimal | None) -> Decimal | None:
            if old is None or a.promo_price is None:
                return None
            return discount_percent(old, a.promo_price)

        return cls(
            promo_price=a.promo_price,
            shown_old_price=a.shown_old_price,
            reference_price=a.reference_price,
            reference_at=a.reference_at,
            promotion_start=a.promotion_start,
            promotion_start_observed=a.promotion_start_observed,
            window_start=a.window_start,
            window_end=a.window_end,
            advertised_discount_percent=pct(a.shown_old_price),
            real_discount_percent=pct(a.reference_price),
        )


class RuleOut(_Out):
    code: str = Field(
        description="`category_exemption` · `lowest_price_30d` · `history_coverage` · "
        "`discount_percent_matches` · `current_price_matches`"
    )
    status: RuleStatus = Field(
        description="`passed` · `failed` (broken) · `warning` · `inconclusive` (not enough "
        "data) · `skipped` (does not apply) · `exempt` (law does not cover the product)"
    )
    critical: bool = Field(description="Critical rules decide the verdict when inconclusive")
    message: str = Field(description="Ready-to-show Uzbek explanation")


class PricePointOut(_Out):
    at: datetime = Field(description="When the crawler observed the price (UTC)")
    amount: Money
    old_amount: Money | None = Field(description="Crossed-out price on the site, if any")
    currency: str
    availability: str = Field(description="`in_stock` · `out_of_stock` · `pre_order` · `unknown`")

    @classmethod
    def of(cls, p: PricePoint) -> "PricePointOut":
        return cls(
            at=p.at,
            amount=p.amount,
            old_amount=p.old_amount,
            currency=p.currency,
            availability=p.availability.value,
        )


class ExtractionOut(_Out):
    """How the photo was read (for support and quality tracking)."""

    model: str = Field(description="Vision model, e.g. `gemini-3.5-flash-lite`")
    prompt_version: str
    confidence: float = Field(ge=0, le=1)


class CheckReportOut(_Out):
    """Result of one check. Render `title` + `summary`, the `rules` list, and a chart of
    `history` with `analysis.referencePrice` and the 30-day window marked."""

    id: str = Field(description="Check id (UUID)")
    checked_at: datetime
    verdict: Verdict = Field(
        description="`compliant` ✅ · `violation` ❌ · `insufficient_data` ⚠️ · "
        "`not_regulated` · `no_promotion` · `product_not_found` · `ambiguous_product` "
        "(show `candidates`, then call /manual with the chosen `productId`)"
    )
    title: str = Field(description="Short Uzbek headline for the verdict")
    summary: str = Field(description="One-paragraph Uzbek explanation with the numbers")
    needs_review: bool = Field(
        description="The AI was unsure of the numbers: show `claim` for the user to confirm; "
        "if they correct it, resend through /manual"
    )
    claim: ClaimOut
    product: ProductOut | None = Field(description="`null` when not found or ambiguous")
    candidates: list[CandidateOut] = Field(description="Search hits, best first")
    analysis: AnalysisOut | None = Field(description="`null` when no product was resolved")
    rules: list[RuleOut]
    history: list[PricePointOut] = Field(description="Price history for the chart, oldest first")
    extraction: ExtractionOut | None = Field(description="Only for photo checks")

    @classmethod
    def of(cls, r: CheckReport) -> "CheckReportOut":
        return cls(
            id=r.id,
            checked_at=r.checked_at,
            verdict=r.verdict,
            title=r.title,
            summary=r.summary,
            needs_review=r.needs_review,
            claim=ClaimOut.of(r.claim),
            product=ProductOut.of(r.product) if r.product else None,
            candidates=[CandidateOut.of(c) for c in r.candidates],
            analysis=AnalysisOut.of(r.analysis) if r.analysis else None,
            rules=[
                RuleOut(
                    code=o.result.code,
                    status=o.result.status,
                    critical=o.result.critical,
                    message=o.message,
                )
                for o in r.rules
            ],
            history=[PricePointOut.of(p) for p in r.history],
            extraction=(
                ExtractionOut(
                    model=r.extraction.model,
                    prompt_version=r.extraction.prompt_version,
                    confidence=r.extraction.confidence,
                )
                if r.extraction
                else None
            ),
        )


class CodeCheckIn(_Out):
    text: str = Field(
        min_length=1,
        max_length=4096,
        description="Decoded QR / barcode text exactly as the scanner returned it",
        examples=["https://idea.uz/product/2369-myshka-mf140-usb-black-2e-mf140ub"],
    )


class ManualCheckIn(_Out):
    """Either `productId` (a candidate the user picked) or a product description. Prices are
    what the user saw; leave them out to check the site's own promotion."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        json_schema_extra={
            "examples": [
                {
                    "productId": "01a222be-5d6e-76a3-9767-e4723ed1cb3b",
                    "oldPrice": "29000",
                    "newPrice": "19000",
                    "discountPercent": "34",
                },
                {
                    "siteCode": "idea",
                    "brand": "2E",
                    "model": "2E-MF140UB",
                    "oldPrice": "29000",
                    "newPrice": "19000",
                },
            ]
        },
    )

    product_id: str | None = Field(default=None, description="Chosen candidate's `product.id`")
    site_code: str | None = None
    brand: str | None = None
    model: str | None = None
    product_name: str | None = None
    old_price: Decimal | None = Field(default=None, gt=0, description="Crossed-out price")
    new_price: Decimal | None = Field(default=None, gt=0, description="Promotional price")
    discount_percent: Decimal | None = Field(default=None, gt=0, lt=100)
    currency: str = Field(default="UZS", pattern=r"^[A-Za-z]{3}$")

    def to_claim(self) -> PromotionClaim:
        return PromotionClaim(
            source=ClaimSource.MANUAL,
            site_code=self.site_code,
            brand=self.brand,
            model=self.model,
            product_name=self.product_name,
            old_price=self.old_price,
            new_price=self.new_price,
            discount_percent=self.discount_percent,
            currency=self.currency.upper(),
        )


class ErrorOut(_Out):
    """Every error has this shape, including request validation errors."""

    error: str = Field(
        description="`invalid_request` · `image_rejected` · `image_too_large` · "
        "`not_a_promotion` · `unsupported_code` · `promotion_not_found` · `extraction_failed` · "
        "`upstream_failed`"
    )
    detail: str = Field(description="Human-readable reason (English, for logs and developers)")


type Tone = Literal["success", "danger", "warning", "neutral", "info"]


class VerdictInfoOut(_Out):
    code: Verdict
    title: str = Field(description="Uzbek label, same as `CheckReport.title`")
    tone: Tone = Field(description="Suggested badge colour")


class MetaOut(_Out):
    """Static reference data for the UI: load once at startup."""

    verdicts: list[VerdictInfoOut]
    rule_codes: list[str] = Field(description="Rule codes in the order they are reported")
    sites: list[str] = Field(description="Marketplaces whose QR codes are recognised")
    max_upload_mb: int
    accepted_image_types: list[str]
    vision_provider: str = Field(description="`gemini` or `anthropic`")


# ---------------------------------------------------------------- promotion explanations (chat)
class ExplainIn(_Out):
    question: str | None = Field(
        default=None,
        max_length=500,
        description="The shopper's question in the chat. Leave out to get a general explanation.",
        examples=["Bu chegirma rostmi?"],
    )


class PriceWindowOut(_Out):
    start: datetime
    end: datetime
    observations: int
    in_stock_observations: int
    min_amount: Money | None = Field(description="Lowest in-stock price in the window")
    max_amount: Money | None
    average_amount: Money | None

    @classmethod
    def of(cls, w: PriceWindowStats) -> "PriceWindowOut":
        return cls(
            start=w.start,
            end=w.end,
            observations=w.observations,
            in_stock_observations=w.in_stock_observations,
            min_amount=w.min_amount,
            max_amount=w.max_amount,
            average_amount=w.average_amount,
        )


class PromotionOut(_Out):
    """The promotion as hisba-main detected it (a run of on-sale prices on the site)."""

    id: str
    status: PromotionStatus = Field(description="`active` or `ended`")
    product: ProductOut
    started_at: datetime
    ended_at: datetime | None
    first_price: PricePointOut = Field(description="Prices when the promotion started")
    last_price: PricePointOut = Field(description="Newest prices inside the promotion")
    before_30_days: PriceWindowOut
    before_120_days: PriceWindowOut

    @classmethod
    def of(cls, p: Promotion) -> "PromotionOut":
        return cls(
            id=p.id,
            status=p.status,
            product=ProductOut.of(p.product),
            started_at=p.started_at,
            ended_at=p.ended_at,
            first_price=PricePointOut.of(p.first_price),
            last_price=PricePointOut.of(p.last_price),
            before_30_days=PriceWindowOut.of(p.before_30_days),
            before_120_days=PriceWindowOut.of(p.before_120_days),
        )


class PromotionExplanationOut(_Out):
    """Chat answer about one promotion. Show `answer` as the assistant message; `check` holds
    the same structured result as the other checks (rules, analysis, history for a chart)."""

    promotion_id: str
    question: str | None = Field(description="The question that was answered, if any")
    answer: str = Field(
        description="Ready-to-show answer (Uzbek, or Russian for Russian questions)"
    )
    answer_source: AnswerSource = Field(
        description="`ai`: worded by the model from checked facts · `template`: the model was "
        "unavailable or its answer was rejected, so a fixed-text answer is returned"
    )
    model: str | None = Field(description="Language model used; `null` for `template`")
    prompt_version: str | None
    verdict: Verdict
    title: str
    promotion: PromotionOut
    check: CheckReportOut

    @classmethod
    def of(cls, e: PromotionExplanation) -> "PromotionExplanationOut":
        return cls(
            promotion_id=e.promotion.id,
            question=e.question,
            answer=e.answer,
            answer_source=e.answer_source,
            model=e.model,
            prompt_version=e.prompt_version,
            verdict=e.report.verdict,
            title=e.report.title,
            promotion=PromotionOut.of(e.promotion),
            check=CheckReportOut.of(e.report),
        )
