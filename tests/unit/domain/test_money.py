from decimal import Decimal

import pytest

from hisba_ai.domain.money import discount_percent, parse_money, parse_percent


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("4999000", Decimal("4999000")),
        ("4 999 000", Decimal("4999000")),
        ("4\u00a0999\u00a0000", Decimal("4999000")),
        ("4,999,000", Decimal("4999000")),
        ("49,99", Decimal("49.99")),
        ("4999000.50", Decimal("4999000.50")),
        ("29.99", Decimal("29.99")),  # a USD tag: the cents must survive
        ("1,299.50", Decimal("1299.50")),
        ("1.299,50", Decimal("1299.50")),
        ("1 299,50", Decimal("1299.50")),
        ("4.999.000", Decimal("4999000")),
        (1500, Decimal("1500")),
        (0.1, Decimal("0.1")),
    ],
)
def test_parse_money(raw: str | int | float, expected: Decimal) -> None:
    assert parse_money(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "abc", "0", "-5", "NaN", "Infinity"])
def test_parse_money_rejects_garbage(raw: str | None) -> None:
    assert parse_money(raw) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("40", Decimal("40")), ("-40%", Decimal("40")), ("12,5", Decimal("12.5"))],
)
def test_parse_percent(raw: str, expected: Decimal) -> None:
    assert parse_percent(raw) == expected


@pytest.mark.parametrize("raw", [None, "0", "100", "150", "x"])
def test_parse_percent_rejects_out_of_range(raw: str | None) -> None:
    assert parse_percent(raw) is None


def test_discount_percent_rounds_half_up() -> None:
    assert discount_percent(Decimal(3), Decimal(2)) == Decimal("33.33")
    assert discount_percent(Decimal(5_000_000), Decimal(3_000_000)) == Decimal("40.00")
    assert discount_percent(Decimal(100), Decimal(120)) == Decimal("0.00")
