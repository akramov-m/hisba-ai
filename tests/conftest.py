from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from hisba_ai.config import Settings
from hisba_ai.domain.product import Availability, PricePoint, ProductInfo
from hisba_ai.domain.promotion import (
    DuringPromotion,
    PriceWindowStats,
    Promotion,
    PromotionStatus,
)

# Day 0 of every test history. The crawler runs at 03:00 Tashkent = 22:00 UTC.
T0 = datetime(2026, 9, 1, 22, 0, tzinfo=UTC)


def day(n: int) -> datetime:
    return T0 + timedelta(days=n)


def point(
    n: int,
    amount: int | str,
    old: int | str | None = None,
    *,
    availability: Availability = Availability.IN_STOCK,
) -> PricePoint:
    return PricePoint(
        at=day(n),
        amount=Decimal(str(amount)),
        old_amount=Decimal(str(old)) if old is not None else None,
        currency="UZS",
        availability=availability,
    )


def daily(start: int, end: int, amount: int, old: int | None = None) -> list[PricePoint]:
    """One observation per day for days ``start`` .. ``end - 1``."""
    return [point(n, amount, old) for n in range(start, end)]


def series(*parts: Iterable[PricePoint]) -> list[PricePoint]:
    return [p for part in parts for p in part]


def make_product(**overrides: str | None) -> ProductInfo:
    values: dict[str, str | None] = {
        "id": "p-1",
        "site_code": "idea",
        "site_name": "Idea",
        "name": "Kir yuvish mashinasi Samsung WW70T4020EE",
        "brand": "Samsung",
        "model": "WW70T4020EE",
        "category": "Kir yuvish mashinalari",
        "url": "https://idea.uz/product/ww70t4020ee",
    }
    values.update(overrides)
    return ProductInfo(**values)  # type: ignore[arg-type]  # test helper, keys match


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None)  # ignore a developer's .env


def _window(points: list[PricePoint], start: datetime, end: datetime) -> PriceWindowStats:
    inside = [p for p in points if start <= p.at < end]
    offered = [p.amount for p in inside if p.offered]
    average = (
        (sum(offered, Decimal(0)) / len(offered)).quantize(Decimal("0.01")) if offered else None
    )
    return PriceWindowStats(
        start=start,
        end=end,
        observations=len(inside),
        in_stock_observations=len(offered),
        min_amount=min(offered, default=None),
        max_amount=max(offered, default=None),
        average_amount=average,
    )


def make_promotion(
    points: list[PricePoint],
    start: int,
    end: int | None = None,
    *,
    promotion_id: str = "promo-1",
    product: ProductInfo | None = None,
) -> Promotion:
    """A promotion over ``points[start..end]`` (inclusive), with windows computed the way
    hisba-main computes them. ``end=None`` means it is still active."""
    last = len(points) - 1 if end is None else end
    run = points[start : last + 1]
    started = points[start].at
    amounts = [p.amount for p in run]
    return Promotion(
        id=promotion_id,
        status=PromotionStatus.ACTIVE if end is None else PromotionStatus.ENDED,
        product=product or make_product(),
        started_at=started,
        ended_at=points[last + 1].at if end is not None and last + 1 < len(points) else None,
        first_price=run[0],
        last_price=run[-1],
        during=DuringPromotion(
            observations=len(run), min_amount=min(amounts), max_amount=max(amounts)
        ),
        last_price_before=points[start - 1] if start > 0 else None,
        before_30_days=_window(points[:start], started - timedelta(days=30), started),
        before_120_days=_window(points[:start], started - timedelta(days=120), started),
        history=tuple(points),
    )
