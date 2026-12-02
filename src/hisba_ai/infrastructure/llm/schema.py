"""Structured-output schema the vision model fills, and its mapping to the domain claim."""

from collections.abc import Collection
from datetime import date

from pydantic import BaseModel, Field

from hisba_ai.domain.claim import ClaimSource, PromotionClaim
from hisba_ai.domain.errors import NotAPromotionError
from hisba_ai.domain.money import parse_money, parse_percent
from hisba_ai.domain.ports import Extraction
from hisba_ai.infrastructure.llm.prompt import PROMPT_VERSION


class ExtractedPromotion(BaseModel):
    """Prices are strings on purpose: the model transcribes the number (cents included, e.g.
    ``"29.99"`` for a USD tag), and ``Decimal`` parsing happens in our code, never through a
    float."""

    is_promotion_image: bool
    store: str | None = None
    site_code: str | None = None
    brand: str | None = None
    model: str | None = None
    product_name: str | None = None
    category: str | None = None
    old_price: str | None = Field(
        default=None, description='plain number, decimal point allowed, e.g. "5999000", "29.99"'
    )
    new_price: str | None = Field(
        default=None, description='plain number, decimal point allowed, e.g. "5999000", "29.99"'
    )
    discount_percent: str | None = Field(default=None, description="number without % sign")
    currency: str | None = None
    promotion_start_date: str | None = Field(
        default=None, description="YYYY-MM-DD, only if a start date is printed"
    )
    confidence: float = 0.0

    def to_claim(self, known_sites: Collection[str]) -> PromotionClaim:
        site = (self.site_code or "").strip().lower() or None
        currency = (self.currency or "UZS").strip().upper()
        return PromotionClaim(
            source=ClaimSource.PHOTO,
            site_code=site if site in known_sites else None,
            store_name=_clean(self.store),
            brand=_clean(self.brand),
            model=_clean(self.model),
            product_name=_clean(self.product_name),
            category=_clean(self.category),
            old_price=parse_money(self.old_price),
            new_price=parse_money(self.new_price),
            discount_percent=parse_percent(self.discount_percent),
            currency=currency if len(currency) == 3 and currency.isalpha() else "UZS",
            promotion_start_date=_parse_date(self.promotion_start_date),
        )

    @property
    def clamped_confidence(self) -> float:
        return min(max(self.confidence, 0.0), 1.0)

    def to_extraction(self, known_sites: Collection[str], *, model: str) -> Extraction:
        """Shared by every provider, so they all reject non-promotion photos the same way."""
        if not self.is_promotion_image:
            raise NotAPromotionError("the photo shows no price tag, banner or product page")
        return Extraction(
            claim=self.to_claim(known_sites),
            confidence=self.clamped_confidence,
            model=model,
            prompt_version=PROMPT_VERSION,
        )


def _parse_date(value: str | None) -> date | None:
    """An unreadable date is ``None``, never a guess (the check then relies on the site)."""
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    text = " ".join(value.split())
    return text or None
