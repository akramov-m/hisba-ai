"""Rejects model answers that mention money amounts not present in the facts.

A language model can "round" 3 450 000 to 3 500 000 or invent a price; for a service that tells
people whether a shop cheated, one wrong number is worse than a plain template answer.
"""

import json
import re
from collections.abc import Mapping

from hisba_ai.domain.ports import JsonValue

_DATE = re.compile(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b")
_YEAR_IN_DATE = re.compile(r"\b\d{1,2}[./-]\d{1,2}[./-](\d{4})\b")
# 4+ digit amounts, plain ("3500000") or grouped by spaces / NBSP / commas ("3 500 000").
_AMOUNT = re.compile(
    r"(?<![\d.,])\d{1,3}(?:[ \u00a0\u202f,]\d{3})+(?![\d])|(?<![\d.,])\d{4,}(?!\d)"
)


def amounts_in(text: str) -> set[int]:
    without_dates = _DATE.sub(" ", text)
    return {int(re.sub(r"\D", "", m)) for m in _AMOUNT.findall(without_dates)}


def unknown_amounts(answer: str, facts: Mapping[str, JsonValue]) -> set[int]:
    """Amounts in ``answer`` that appear nowhere in ``facts``. Empty means the answer is safe.

    Dates in the facts are kept when collecting allowed numbers, so "2026-yil" is not flagged.
    """
    text = json.dumps(facts, ensure_ascii=False)
    allowed = amounts_in(text) | {int(year) for year in _YEAR_IN_DATE.findall(text)}
    return amounts_in(answer) - allowed
