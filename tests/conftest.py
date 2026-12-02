from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from hisba_ai.config import Settings
from hisba_ai.domain.product import Availability, PricePoint, ProductInfo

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
