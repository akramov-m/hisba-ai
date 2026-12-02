"""Product categories the law does not cover (the list is configuration, not code)."""

from collections.abc import Iterable

from hisba_ai.domain.rules.base import Rule, RuleContext
from hisba_ai.domain.verdict import RuleResult, RuleStatus


class CategoryExemptionRule(Rule):
    """Case-insensitive substring match of the product category against exempt keywords.

    Site categories are free text in several languages ("Бытовая химия", "Maishiy kimyo"), so
    keywords are matched as substrings rather than as exact category ids.
    """

    code = "category_exemption"

    def __init__(self, exempt_keywords: Iterable[str]) -> None:
        self._keywords = tuple(_fold(k) for k in exempt_keywords if k.strip())

    def evaluate(self, ctx: RuleContext) -> RuleResult:
        category = ctx.product.category or ctx.claim.category
        if not category:
            return self._result(RuleStatus.PASSED, {"category": None})
        folded = _fold(category)
        for keyword in self._keywords:
            if keyword in folded:
                return self._result(RuleStatus.EXEMPT, {"category": category, "keyword": keyword})
        return self._result(RuleStatus.PASSED, {"category": category})


# Uzbek Latin writes the o'/g' apostrophe in several ways (U+2018, U+2019, U+02BB, U+02BC,
# backtick, acute accent); sites mix them, so all fold to a plain apostrophe.
_APOSTROPHES = str.maketrans(dict.fromkeys("\u2018\u2019\u02bb\u02bc`\u00b4", "'"))


def _fold(text: str) -> str:
    return " ".join(text.translate(_APOSTROPHES).casefold().split())
