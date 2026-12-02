"""A fake-discount warning: hisba-main's detector flagged a promotion and an administrator sent it
to the ``warning-promotion`` topic so a report can be prepared and mailed.

hisba-main's evidence is kept as it arrived; this service re-checks the same promotion with its
own rules and puts both side by side in the report.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from hisba_ai.domain.promotion import Promotion


class FakeDiscountType(StrEnum):
    # The price was raised shortly before the promotion and the "discount" brought it back.
    PRICE_RAISED_BEFORE_DISCOUNT = "price_raised_before_discount"
    # The crossed-out price is higher than any price seen in the 30 days before.
    INFLATED_OLD_PRICE = "inflated_old_price"


@dataclass(frozen=True, slots=True)
class FakeDiscountEvidence:
    """hisba-main's numbers for the detection (its own 30-day window, in-stock rows only)."""

    promotion_id: str
    promotion_started_at: datetime
    promotion_amount: Decimal
    currency: str
    observations_before: int
    claimed_old_amount: Decimal | None = None
    claimed_discount_percent: Decimal | None = None
    real_discount_percent: Decimal | None = None
    lowest_price_before: Decimal | None = None
    highest_price_before: Decimal | None = None
    # Set only for PRICE_RAISED_BEFORE_DISCOUNT: the largest raise inside the window.
    price_before_raise: Decimal | None = None
    raised_price: Decimal | None = None
    raise_percent: Decimal | None = None
    raised_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class FakeDiscount:
    id: str
    status: str
    types: tuple[FakeDiscountType, ...]
    evidence: FakeDiscountEvidence
    detections_count: int
    detected_at: datetime | None = None
    last_detected_at: datetime | None = None
    review_note: str | None = None


@dataclass(frozen=True, slots=True)
class Sender:
    """The administrator who sent the warning."""

    full_name: str | None = None
    email: str | None = None
    role: str | None = None


@dataclass(frozen=True, slots=True)
class PromotionWarning:
    message_id: str
    sent_at: datetime
    fake_discount: FakeDiscount
    promotion: Promotion
    sent_by: Sender | None = None
