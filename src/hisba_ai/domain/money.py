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


def parse_money(value: str | int | float | Decimal | None) -> Decimal | None:
    """Parses a model- or user-supplied amount into a positive ``Decimal``.

    Accepts ``"4 999 000"``, ``"4,999,000"``, ``"4.999.000"``, ``"4999000.00"``, ``"29.99"``,
    ``"1 299,50"`` and ``"1.299,50"``. Cents are kept: ``"29.99"`` is 29.99, never 2999.
    Returns ``None`` for missing or unparsable input instead of guessing: a wrong price is worse
    than no price.
    """
    if value is None:
        return None
    if isinstance(value, float):
        value = str(value)
    text = str(value).strip().replace("\u00a0", "").replace("\u202f", "").replace(" ", "")
    if not text:
        return None
    if "," in text and "." in text:
        # Both marks: the last one is the decimal mark ("1.299,50" / "1,299.50").
        decimal_mark = "," if text.rfind(",") > text.rfind(".") else "."
        thousands = "." if decimal_mark == "," else ","
        text = text.replace(thousands, "").replace(decimal_mark, ".")
    elif "," in text:
        text = _single_mark(text, ",")
    elif text.count(".") > 1:
        # "4.999.000": several dots can only be thousands separators.
        text = _single_mark(text, ".")
    try:
        amount = Decimal(text)
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount <= 0:
        return None
    return amount


def _single_mark(text: str, mark: str) -> str:
    """One kind of separator only. Repeated, or followed by exactly 3 digits ("4,999,000"),
    it separates thousands; otherwise it is the decimal mark ("49,99")."""
    head, _, tail = text.rpartition(mark)
    if text.count(mark) > 1 or (len(tail) == 3 and head):
        return text.replace(mark, "")
    return f"{head}.{tail}"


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
