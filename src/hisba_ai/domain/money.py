"""Money helpers. Money is always ``Decimal``; percentages are rounded only for display."""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

_HUNDRED = Decimal(100)
_PERCENT_STEP = Decimal("0.01")


def discount_percent(old: Decimal, new: Decimal) -> Decimal:
    """Discount of ``new`` relative to ``old`` in percent, 2 decimals, half-up.

    Same formula as hisba-crawler's ``message.discount_percent``, so numbers shown to the user
    match the ones the crawler publishes. A price that did not go down is a 0% discount.
    """
    if old <= 0 or new >= old:
        return Decimal("0.00")
    return ((old - new) * _HUNDRED / old).quantize(_PERCENT_STEP, rounding=ROUND_HALF_UP)


def markup_percent(base: Decimal, price: Decimal) -> Decimal:
    """How much ``price`` is above ``base`` in percent (2 decimals, half-up); 0 if not above.

    The other side of a 0% discount: a promotional price above the lowest price of the 30 days
    before is a price increase, and the report says by how much.
    """
    if base <= 0 or price <= base:
        return Decimal("0.00")
    return ((price - base) * _HUNDRED / base).quantize(_PERCENT_STEP, rounding=ROUND_HALF_UP)


def parse_money(value: str | int | float | Decimal | None) -> Decimal | None:
    """Parses a model- or user-supplied amount into a positive ``Decimal``.

    Accepts ``"4 999 000"``, ``"4,999,000"``, ``"4999000.00"``. Returns ``None`` for missing or
    unparsable input instead of guessing: a wrong price is worse than no price.
    """
    if value is None:
        return None
    if isinstance(value, float):
        value = str(value)
    text = str(value).strip().replace("\u00a0", "").replace(" ", "")
    if not text:
        return None
    # "4,999,000" (thousands) vs "49,99" (decimal comma): a comma followed by exactly 3 digits
    # is a thousands separator; otherwise it is the decimal mark.
    if "," in text and "." not in text:
        head, _, tail = text.rpartition(",")
        text = text.replace(",", "") if len(tail) == 3 and head else f"{head}.{tail}"
    else:
        text = text.replace(",", "")
    try:
        amount = Decimal(text)
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount <= 0:
        return None
    return amount


def parse_percent(value: str | int | float | Decimal | None) -> Decimal | None:
    """Parses ``"40"``, ``"40%"``, ``"-40%"`` into ``Decimal("40")``.

    Returns ``None`` outside (0, 100).
    """
    if value is None:
        return None
    text = str(value).strip().replace("%", "").replace(",", ".").lstrip("-").strip()
    try:
        percent = Decimal(text)
    except InvalidOperation:
        return None
    if not percent.is_finite() or percent <= 0 or percent >= _HUNDRED:
        return None
    return percent
